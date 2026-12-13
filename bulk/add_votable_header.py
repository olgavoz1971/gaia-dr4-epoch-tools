#!/usr/bin/env python3
"""
Add ESA's VOTable header to output files that were written without it.

eb_epoch_download.py versions before commit 4022644 wrote *_eb.parquet files
without the 'IVOA.VOTable-Parquet.*' metadata of the original DR4 files
(PARAMs, units, UCDs, descriptions). This script puts it back, so every file
becomes VOTable-Parquet again:  Table.read(f, format="parquet.votable")
(that reader needs astropy >= 7.0, i.e. Python >= 3.11; this script does not).

    python add_votable_header.py --out /data/gdr4_eb
    python add_votable_header.py --out /data/gdr4_eb --header-from EpochPhotometry_000_001_001.parquet

* The header is taken from one ESA file. By default only its footer is read
  from the CDN (~16 KB). All DR4 epoch-photometry files carry the same header.
* Each file is rewritten to a temporary file, the row count is checked, and only
  then is the original replaced: a crash or Ctrl+C never leaves a broken file.
* Files that already have the header are skipped, so you can rerun it any time.
* Run it AFTER eb_epoch_download.py has finished (not while it is writing).

Requires: Python >= 3.10, duckdb >= 1.1.
"""
import argparse
import glob
import os
import sys
import time

import duckdb

DEFAULT_HEADER_FILE = ("https://cdn.gea.esac.esa.int/Gaia/gdr4/Photometry/EpochPhotometry/"
                       "data/region=000/sector_001/EpochPhotometry_000_001_001.parquet")
KEY_PREFIX = "IVOA.VOTable-Parquet."


def read_header(con, parquet_file):
    """The IVOA.VOTable-Parquet.* key/value pairs of a parquet file ({} if none)."""
    rows = con.execute(
        f"SELECT decode(key), decode(value) FROM parquet_kv_metadata('{parquet_file}') "
        f"WHERE decode(key) LIKE '{KEY_PREFIX}%'").fetchall()
    return dict(rows)


def kv_clause(header):
    pairs = ", ".join("'%s': '%s'" % (k, v.replace("'", "''")) for k, v in header.items())
    return f"KV_METADATA {{{pairs}}}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="the --out folder of eb_epoch_download.py")
    ap.add_argument("--header-from", default=DEFAULT_HEADER_FILE,
                    help="an original DR4 epoch-photometry parquet file (local path or URL)")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.out, "eb", "**", "*.parquet"), recursive=True))
    if not files:
        sys.exit(f"no parquet files under {args.out}/eb")
    parts = glob.glob(os.path.join(args.out, "tmp", "*.part"))
    if parts:
        print(f"note: {len(parts)} unfinished downloads in {args.out}/tmp - "
              f"make sure eb_epoch_download.py is not running right now.")

    con = duckdb.connect()
    # Each file is read once: DuckDB's external file cache only costs memory, and in
    # DuckDB 1.5.x it keeps every file read (incl. the .tmp copies) until the end.
    con.execute("SET enable_external_file_cache = false")
    if args.header_from.startswith("http"):
        con.execute("INSTALL httpfs; LOAD httpfs;")
    header = read_header(con, args.header_from)
    if not header:
        sys.exit(f"{args.header_from} has no VOTable header")
    print(f"header from {args.header_from}: {', '.join(header)} "
          f"({sum(len(v) for v in header.values()):,} characters)")
    clause = kv_clause(header)

    fixed = skipped = 0
    t0 = time.time()
    for i, f in enumerate(files, 1):
        if read_header(con, f) == header:
            skipped += 1
            continue
        tmp = f + ".tmp"
        n_old = con.execute(f"SELECT count(*) FROM read_parquet('{f}')").fetchall()[0][0]
        n_new = con.execute(
            f"COPY (SELECT * FROM read_parquet('{f}', hive_partitioning=false) "
            f"ORDER BY source_id, transit_id) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, {clause})"
        ).fetchall()[0][0]
        if n_new != n_old or read_header(con, tmp) != header:
            os.remove(tmp)
            sys.exit(f"check failed for {f} ({n_old} rows before, {n_new} after); file left unchanged")
        os.replace(tmp, f)
        fixed += 1
        if fixed % 500 == 0:
            print(f"  {i:,}/{len(files):,} files, {time.time()-t0:.0f}s", flush=True)

    print(f"done: {fixed:,} files got the header, {skipped:,} already had it "
          f"({len(files):,} files, {time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
