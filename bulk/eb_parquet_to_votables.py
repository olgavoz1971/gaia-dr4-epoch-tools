#!/usr/bin/env python3
"""
Turn the output of eb_epoch_download.py into one VOTable per star.

    python eb_parquet_to_votables.py --in /data/gdr4_eb --out /data/gdr4_eb_votables
    python eb_parquet_to_votables.py --in /data/gdr4_eb --out /data/gdr4_eb_votables --status

For every star in IN/eb/region=R/sector_S/*_eb.parquet it writes
OUT/region=R/sector_S/lc_<source_id>.vot: the star's light curve with all
filters (G, BP, RP) in one table, in BINARY2 (or TABLEDATA with --tabledata).
Each file is made exactly like simple_scripts/04_extract_light_curve.py does:
  * ESA's VOTable header from the parquet footer, kept as text, unchanged
    (RESOURCE, TIMESYS, PARAMs, FIELDs with units, UCDs, utypes, descriptions);
  * the three PHOTCAL groups (G, BP, RP) of ESA's DataLink service, copied
    verbatim from simple_scripts/photcal_borrowed_from_datalink_gdr4.xml. The
    parquet files have no photometric calibration annotation; DataLink has.
    These groups are NOT our invention and NOT corrected: they are ESA's
    DataLink annotation, borrowed as a documented last resort (provenance in
    that file). Use --no-photcal to leave them out;
  * source_id, and solution_id if it is the same in all rows of the star,
    become PARAMs instead of columns, as in ESA's DataLink responses. ESA's
    FIELD element is turned into a PARAM in place: name, datatype, UCD and
    DESCRIPTION stay ESA's, only value="..." is added (--keep-columns: no);
  * a title for the document: <DESCRIPTION>Gaia DR4 <source_id> epoch
    photometry</DESCRIPTION>, first in <VOTABLE>;
  * the TABLE name: "Epoch photometry for Gaia DR4 <source_id>" instead of
    ESA's "epoch_photometry" (the TABLE's DESCRIPTION stays ESA's);
  * the rows, encoded by astropy.
Apart from those additions, the header is ESA's parquet header, not a copy of
DataLink's layout (which differs in details, e.g. VOTable version, PARAM order).

* The parquet files are only read, never changed or deleted.
* Resumable: a parquet file is recorded in OUT/_done.txt when all its stars are
  written; after a crash or Ctrl+C, rerun the same command. Every VOTable is
  written to a temporary name first, so no half-written .vot is left behind.
* Parallel: --workers processes (default: number of CPUs), one parquet file each.
* Needs: Python >= 3.10, astropy, pyarrow (no network).
"""
import argparse
import glob
import os
import signal
import sys
import time
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "simple_scripts"))


def convert(job):
    """One parquet file -> one VOTable per star. Returns (relative path, stars, rows, bytes)."""
    path, rel, out_dir, binary, photcal, keep_columns = job
    import pyarrow.parquet as pq
    from astropy.table import Table
    from dr4_tools import write_votable

    kv = pq.read_schema(path).metadata
    table = Table.read(path, format="parquet")
    os.makedirs(out_dir, exist_ok=True)
    stars = written = 0
    for star in table.group_by("source_id").groups:
        source_id = star["source_id"][0]
        out = os.path.join(out_dir, f"lc_{source_id}.vot")
        tmp = out + ".tmp"
        params = ()
        if not keep_columns:
            params = ("source_id",)
            if len(set(star["solution_id"].tolist())) == 1:
                params += ("solution_id",)
        write_votable(star, kv, tmp, binary=binary, photcal=photcal, as_params=params,
                      title=f"Gaia DR4 {source_id} epoch photometry",
                      table_name=f"Epoch photometry for Gaia DR4 {source_id}")
        os.replace(tmp, out)
        stars += 1
        written += os.path.getsize(out)
    return rel, stars, len(table), written


def ignore_sigint():
    signal.signal(signal.SIGINT, signal.SIG_IGN)       # the main process handles Ctrl+C


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="inp", required=True, help="the --out folder of eb_epoch_download.py")
    ap.add_argument("--out", required=True, help="folder for the VOTables")
    ap.add_argument("--workers", type=int, default=os.cpu_count(), help="parallel processes (default: all CPUs)")
    ap.add_argument("--tabledata", action="store_true", help="TABLEDATA (readable XML) instead of BINARY2")
    ap.add_argument("--no-photcal", action="store_true", help="leave out the PHOTCAL groups borrowed from DataLink")
    ap.add_argument("--keep-columns", action="store_true",
                    help="keep source_id and solution_id as columns (default: PARAMs, as DataLink)")
    ap.add_argument("--max-files", type=int, help="convert at most this many parquet files (for a test)")
    ap.add_argument("--status", action="store_true", help="print progress and exit")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.inp, "eb", "**", "*_eb.parquet"), recursive=True))
    if not files:
        sys.exit(f"no *_eb.parquet files under {args.inp}/eb")
    os.makedirs(args.out, exist_ok=True)
    done_file = os.path.join(args.out, "_done.txt")
    done = set()
    if os.path.exists(done_file):
        done = {line.split("\t")[0] for line in open(done_file) if line.strip()}

    rel = {f: os.path.relpath(f, os.path.join(args.inp, "eb")) for f in files}
    todo = [f for f in files if rel[f] not in done]
    if args.status:
        stars = sum(int(line.split("\t")[1]) for line in open(done_file)) if done else 0
        print(f"parquet files done: {len(files) - len(todo):,} / {len(files):,}; "
              f"stars written: {stars:,}")
        return
    if args.max_files:
        todo = todo[:args.max_files]
    print(f"{len(files):,} parquet files, {len(files) - len(todo) if not args.max_files else len(done):,} "
          f"already done, {len(todo):,} to do, {args.workers} workers -> {args.out}", flush=True)

    jobs = [(f, rel[f], os.path.join(args.out, os.path.dirname(rel[f])),
             not args.tabledata, not args.no_photcal, args.keep_columns) for f in todo]
    t0 = time.time()
    n_files = n_stars = n_bytes = 0
    pool = Pool(args.workers, initializer=ignore_sigint)
    try:
        with open(done_file, "a") as log:
            for r, stars, rows, written in pool.imap_unordered(convert, jobs):
                log.write(f"{r}\t{stars}\t{rows}\n")
                log.flush()
                os.fsync(log.fileno())
                n_files += 1
                n_stars += stars
                n_bytes += written
                if n_files % 100 == 0 or n_files == len(jobs):
                    dt = time.time() - t0
                    eta = dt / n_files * (len(jobs) - n_files) / 3600
                    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {n_files:,}/{len(jobs):,} files, "
                          f"{n_stars:,} stars, {n_bytes / 1e9:.1f} GB, {n_stars / dt:.0f} stars/s, "
                          f"ETA {eta:.1f} h", flush=True)
        pool.close()
    except KeyboardInterrupt:
        pool.terminate()
        sys.exit("\nstopped; rerun the same command to continue (finished parquet files are skipped)")
    finally:
        pool.join()
    for leftover in glob.glob(os.path.join(args.out, "**", "*.vot.tmp"), recursive=True):
        os.remove(leftover)
    print(f"done: {n_files:,} parquet files, {n_stars:,} stars, {n_bytes / 1e9:.1f} GB "
          f"in {(time.time() - t0) / 3600:.2f} h")


if __name__ == "__main__":
    main()
