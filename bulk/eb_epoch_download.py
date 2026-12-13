#!/usr/bin/env python3
"""
Gaia DR4 epoch photometry -> keep only target sources (eclipsing binaries).

For every parquet file of the DR4 EpochPhotometry dataset (33,470 files, ~7.1 TB):
    download whole file -> keep rows whose source_id is in the target list
    -> write the small result parquet -> delete the raw file.

Every output file keeps ESA's VOTable header (IVOA VOTable-Parquet: PARAMs, units,
UCDs, descriptions), so it reads as a VOTable with astropy >= 7.0 (Python >= 3.11):
    Table.read("EpochPhotometry_3112_002_001_eb.parquet", format="parquet.votable")

Peak disk use is about (workers x 230 MB) for raw files, plus the output (tens of GB).

Robustness
  * Every finished file is recorded in OUT/done.tsv. A rerun skips them, so a crash,
    reboot or Ctrl+C never loses finished work.
  * Partial downloads are kept (OUT/tmp/*.part) and resumed with HTTP Range, so a
    dropped connection does not re-download what was already received.
  * Network errors (no route, DNS, timeout, reset, stall) are retried forever with
    back-off (max 10 min between tries): a long internet outage just pauses the job.
  * Other errors (HTTP error, wrong size, unreadable parquet) are retried
    --max-attempts times; then the file goes to OUT/failed.tsv and the job moves on.
    A rerun tries failed files again.
  * Downloads pause when free disk space drops below --min-free-gb.
  * Ctrl+C (or kill PID): stops cleanly within seconds, keeps partial downloads.

Usage
  python eb_epoch_download.py --ids eb_ids.csv --out /data/gdr4_eb            # run / resume
  python eb_epoch_download.py --ids eb_ids.csv --out /data/gdr4_eb --max-files 3   # quick test
  python eb_epoch_download.py --out /data/gdr4_eb --status                    # progress report

  --ids accepts .csv (column source_id, or the first column), .txt (one id per line),
  .parquet, or .vot/.xml (VOTable; needs astropy).

Requires: Python >= 3.10, duckdb >= 1.1, curl.
"""
import argparse
import datetime as dt
import hashlib
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import duckdb

CDN = "https://cdn.gea.esac.esa.int/"
LIST_API = "https://gaia-dr4.eu-1.cdn77-storage.com/"
PREFIX = "Gaia/gdr4/Photometry/EpochPhotometry/data/"
S3NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"

# curl exit codes that mean "network trouble": retry forever, never mark the file failed.
#  5/6 DNS, 7 connect, 16 HTTP2, 18 partial file, 28 timeout/stall, 35 TLS, 52 empty reply,
# 55/56 send/recv error, 92 HTTP2 stream
NETWORK_ERRORS = {5, 6, 7, 16, 18, 28, 35, 52, 55, 56, 92}

stop = threading.Event()
log_lock = threading.Lock()
LOG_FILE = None


def log(msg):
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    with log_lock:
        print(line, flush=True)
        if LOG_FILE:
            with open(LOG_FILE, "a") as f:
                f.write(line + "\n")


def append_line(path, line):
    """Append one line and force it to disk (the resume log must survive a crash)."""
    with log_lock:
        with open(path, "a") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())


def sleep_unless_stopped(seconds):
    stop.wait(seconds)


# ---------------------------------------------------------------- file list
def list_remote_files():
    """All parquet keys + sizes from the bucket listing (paged, 1000 keys a page)."""
    files, marker, page = [], "", 0
    while True:
        q = {"prefix": PREFIX}
        if marker:
            q["marker"] = marker
        url = LIST_API + "?" + urllib.parse.urlencode(q)
        delay = 10
        while True:
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    root = ET.fromstring(r.read())
                break
            except Exception as e:  # network trouble: wait and retry
                if stop.is_set():
                    sys.exit(1)
                log(f"listing failed ({e}); retry in {delay}s")
                sleep_unless_stopped(delay)
                delay = min(delay * 2, 600)
        keys = []
        for c in root.findall(S3NS + "Contents"):
            key = c.findtext(S3NS + "Key")
            keys.append(key)
            if key.endswith(".parquet"):
                files.append((key, int(c.findtext(S3NS + "Size"))))
        page += 1
        if page % 10 == 0:
            log(f"  listing: {len(files)} files so far")
        if (root.findtext(S3NS + "IsTruncated") or "").lower() != "true" or not keys:
            break
        marker = root.findtext(S3NS + "NextMarker") or keys[-1]
    return files


def read_size_list(path):
    """Read a 'path<TAB>size' list such as _data_file_sizes.txt."""
    files = []
    for line in open(path):
        if not line.strip():
            continue
        p, size = line.rstrip("\n").split("\t")
        p = p.lstrip("./")
        if p.startswith("data/"):
            p = p[len("data/"):]
        if not p.startswith(PREFIX):
            p = PREFIX + p
        files.append((p, int(size)))
    return files


def get_file_list(out, file_list_arg):
    path = os.path.join(out, "files.tsv")
    if os.path.exists(path):
        return read_size_list_plain(path)
    if file_list_arg:
        files = read_size_list(file_list_arg)
        log(f"file list: {len(files)} files from {file_list_arg}")
    else:
        log("file list: reading the remote bucket listing (once) ...")
        files = list_remote_files()
        log(f"file list: {len(files)} files")
    files.sort()
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        for k, s in files:
            f.write(f"{k}\t{s}\n")
    os.replace(tmp, path)
    return files


def read_size_list_plain(path):
    out = []
    for line in open(path):
        k, s = line.rstrip("\n").split("\t")
        out.append((k, int(s)))
    return out


# ---------------------------------------------------------------- target ids
def load_ids(con, path):
    low = path.lower()
    if low.endswith((".vot", ".xml", ".votable")):
        from astropy.io.votable import parse_single_table
        arr = parse_single_table(path).array
        col = next((c for c in arr.dtype.names if c.lower() == "source_id"), arr.dtype.names[0])
        import pandas as pd
        ids_df = pd.DataFrame({"source_id": arr[col].astype("int64")})
        con.register("ids_df", ids_df)
        src = "SELECT source_id FROM ids_df"
    else:
        if low.endswith(".parquet"):
            rel = f"read_parquet('{path}')"
        elif low.endswith(".txt"):
            rel = f"read_csv('{path}', header=false, columns={{'source_id': 'BIGINT'}})"
        else:
            rel = f"read_csv('{path}', auto_detect=true)"
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall()]
        col = next((c for c in cols if c.lower() == "source_id"), cols[0])
        src = f'SELECT "{col}" AS source_id FROM {rel}'
    con.execute(f"CREATE TABLE ids AS SELECT DISTINCT CAST(source_id AS BIGINT) AS source_id "
                f"FROM ({src}) WHERE source_id IS NOT NULL ORDER BY 1")
    n, h = con.execute("SELECT count(*), coalesce(sum(hash(source_id)), 0) FROM ids").fetchone()
    if n == 0:
        sys.exit(f"no source_ids read from {path}")
    return n, hashlib.sha1(str(h).encode()).hexdigest()[:12]


def check_same_ids(out, n, fingerprint, force):
    """Refuse to mix outputs filtered with two different id lists."""
    path = os.path.join(out, "ids_fingerprint.txt")
    now = f"{n} {fingerprint}"
    if os.path.exists(path):
        before = open(path).read().strip()
        if before != now and not force:
            sys.exit(f"The id list differs from the one used before ({before} vs {now}).\n"
                     f"Use a new --out folder, or --force to continue anyway.")
    with open(path, "w") as f:
        f.write(now + "\n")


# ---------------------------------------------------------------- download
running = set()          # curl processes, so a stop can terminate them
running_lock = threading.Lock()


def curl(url, part, limit_rate):
    cmd = ["curl", "--silent", "--show-error", "--fail", "--location",
           "--connect-timeout", "30",
           "--speed-limit", "5000", "--speed-time", "120",   # abort a stalled transfer
           "--continue-at", "-", "--output", part, url]
    if limit_rate:
        cmd[1:1] = ["--limit-rate", limit_rate]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    with running_lock:
        running.add(p)
    try:
        _, err = p.communicate()
    finally:
        with running_lock:
            running.discard(p)
    return p.returncode, err.strip()


class FileFailed(Exception):
    pass


def download(url, part, size, args):
    """Download to `part` until it has exactly `size` bytes. Returns False if stopped."""
    hard_errors = 0
    net_delay = 10
    while not stop.is_set():
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have == size:
            return True
        if have > size:
            os.remove(part)
            continue
        wait_for_disk(os.path.dirname(part), size - have, args.min_free_gb)
        if stop.is_set():
            return False
        rc, err = curl(url, part, args.limit_rate)
        if stop.is_set():
            return False
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if rc == 0 and have == size:
            return True
        if rc in NETWORK_ERRORS:
            log(f"network problem on {os.path.basename(part)} (curl {rc}: {err}); "
                f"have {have/1e6:.0f}/{size/1e6:.0f} MB, resume in {net_delay}s")
            sleep_unless_stopped(net_delay)
            net_delay = min(net_delay * 2, 600)
            continue
        net_delay = 10
        if rc == 33:  # server refused byte ranges: start this file again
            os.remove(part)
        hard_errors += 1
        msg = f"curl {rc}: {err}" if rc else f"size {have} != expected {size}"
        if hard_errors >= args.max_attempts:
            raise FileFailed(msg)
        delay = min(30 * 2 ** (hard_errors - 1), 900)
        log(f"error on {os.path.basename(part)} ({msg}); try {hard_errors}/{args.max_attempts}, "
            f"again in {delay}s")
        sleep_unless_stopped(delay)
    return False


def wait_for_disk(folder, need_bytes, min_free_gb):
    warned = False
    while not stop.is_set():
        free = shutil.disk_usage(folder).free
        if free - need_bytes >= min_free_gb * 1e9:
            if warned:
                log("disk space OK again, continuing")
            return
        if not warned:
            log(f"low disk space ({free/1e9:.1f} GB free, need {min_free_gb} GB + file); waiting")
            warned = True
        sleep_unless_stopped(60)


# ---------------------------------------------------------------- one file
def process(key, size, base_con, args, out):
    rel = key[len(PREFIX):]                                   # region=.../sector_.../X.parquet
    name = os.path.basename(rel)
    part = os.path.join(out, "tmp", name + ".part")
    result = os.path.join(out, "eb", rel[:-len(".parquet")] + "_eb.parquet")
    result_tmp = result + ".tmp"
    url = args.base_url + key

    t0 = time.time()
    attempts = 0
    while True:
        if not download(url, part, size, args):
            return None                                       # stopped; .part kept for resume
        t_dl = time.time() - t0
        os.makedirs(os.path.dirname(result), exist_ok=True)
        try:
            cur = base_con.cursor()
            n = cur.execute(
                f"COPY (SELECT f.* FROM read_parquet('{part}', hive_partitioning=false) f "
                f"SEMI JOIN ids t ON f.source_id = t.source_id "
                f"ORDER BY f.source_id, f.transit_id) "
                f"TO '{result_tmp}' (FORMAT parquet, COMPRESSION zstd"
                f"{votable_header(cur, part)})").fetchone()[0]
            cur.close()
            break
        except duckdb.Error as e:                             # damaged download: fetch again
            attempts += 1
            os.remove(part)
            if os.path.exists(result_tmp):
                os.remove(result_tmp)
            if attempts >= args.max_attempts:
                raise FileFailed(f"cannot read parquet: {e}")
            log(f"{name}: unreadable after download ({e}); downloading again")
    if n:
        os.replace(result_tmp, result)
    else:
        os.remove(result_tmp)
    os.remove(part)                                           # free the disk at once
    return n, t_dl, time.time() - t0


def votable_header(cur, parquet_file):
    """
    ESA's DR4 parquet files are VOTable-Parquet (IVOA): the footer holds a full
    VOTable header (PARAMs, units, UCDs, descriptions) under the keys
    'IVOA.VOTable-Parquet.*'. Return a KV_METADATA clause that copies those keys
    unchanged into the output file, so the output is VOTable-Parquet too
    (astropy >= 7.0: Table.read(f, format='parquet.votable')).
    """
    rows = cur.execute(
        f"SELECT decode(key), decode(value) FROM parquet_kv_metadata('{parquet_file}') "
        f"WHERE decode(key) LIKE 'IVOA.VOTable-Parquet.%'").fetchall()
    if not rows:
        return ""
    pairs = ", ".join("'%s': '%s'" % (k, v.replace("'", "''")) for k, v in rows)
    return f", KV_METADATA {{{pairs}}}"


# ---------------------------------------------------------------- main loop
def run(args):
    out = args.out
    os.makedirs(os.path.join(out, "tmp"), exist_ok=True)
    os.makedirs(os.path.join(out, "eb"), exist_ok=True)

    con = duckdb.connect()
    con.execute(f"SET threads TO {args.duckdb_threads}")
    # Each file is read once, so DuckDB's external file cache only costs memory.
    # DuckDB 1.5.x keeps ~21 MB per file read in it, also after the file is deleted:
    # the process grows by GBs per hour and is eventually "Killed" (out of memory).
    con.execute("SET enable_external_file_cache = false")
    if args.memory_limit:
        con.execute(f"SET memory_limit = '{args.memory_limit}'")
    n_ids, fp = load_ids(con, args.ids)
    log(f"target ids: {n_ids:,} distinct source_ids from {args.ids}")
    check_same_ids(out, n_ids, fp, args.force)

    files = get_file_list(out, args.file_list)
    done = read_done(out)
    todo = [(k, s) for k, s in files if k not in done]
    if args.regions:
        want = set(args.regions.split(","))
        todo = [(k, s) for k, s in todo if k[len(PREFIX):].split("/")[0][7:] in want]
    if args.max_files:
        todo = todo[:args.max_files]
    total_bytes = sum(s for _, s in todo)
    log(f"files: {len(files):,} total, {len(done):,} already done, {len(todo):,} to do "
        f"({total_bytes/1e12:.2f} TB), {args.workers} workers")
    if not todo:
        return 0

    q = queue.Queue()
    for item in todo:
        q.put(item)
    stats = {"files": 0, "bytes": 0, "rows": 0, "failed": 0}
    t_start = time.time()

    def worker():
        while not stop.is_set():
            try:
                key, size = q.get_nowait()
            except queue.Empty:
                return
            name = os.path.basename(key)
            try:
                r = process(key, size, con, args, out)
            except FileFailed as e:
                append_line(os.path.join(out, "failed.tsv"),
                            f"{key}\t{e}\t{dt.datetime.now().isoformat(timespec='seconds')}")
                log(f"FAILED {name}: {e} (will be retried on the next run)")
                with log_lock:
                    stats["failed"] += 1
                continue
            except Exception as e:  # unexpected: record it and keep the job alive
                append_line(os.path.join(out, "failed.tsv"),
                            f"{key}\t{type(e).__name__}: {e}\t{dt.datetime.now().isoformat(timespec='seconds')}")
                log(f"FAILED {name}: {type(e).__name__}: {e}")
                with log_lock:
                    stats["failed"] += 1
                continue
            if r is None:
                return
            n, t_dl, t_all = r
            append_line(os.path.join(out, "done.tsv"),
                        f"{key}\t{size}\t{n}\t{t_all:.1f}\t{dt.datetime.now().isoformat(timespec='seconds')}")
            with log_lock:
                stats["files"] += 1
                stats["bytes"] += size
                stats["rows"] += n
                el = time.time() - t_start
                rate = stats["bytes"] / el
                left = total_bytes - stats["bytes"]
                eta_h = left / rate / 3600 if rate else 0
                fdone, fbytes = stats["files"], stats["bytes"]
            log(f"done {fdone:,}/{len(todo):,} {name}: {n:,} rows, {size/1e6:.0f} MB in {t_dl:.0f}s | "
                f"avg {rate/1e6:.1f} MB/s, {fbytes/1e9:.1f} GB so far, ETA {eta_h:.1f} h")

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(args.workers)]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        for t in threads:
            t.join(timeout=1)

    el = time.time() - t_start
    log(f"session end: {stats['files']:,} files, {stats['bytes']/1e9:.1f} GB in {el/3600:.2f} h, "
        f"{stats['rows']:,} rows kept, {stats['failed']} failed"
        + ("  [stopped; rerun the same command to resume]" if stop.is_set() else ""))
    return 1 if stats["failed"] or stop.is_set() else 0


def read_done(out):
    path = os.path.join(out, "done.tsv")
    if not os.path.exists(path):
        return set()
    return {line.split("\t", 1)[0] for line in open(path) if line.strip()}


def status(args):
    out = args.out
    fl = os.path.join(out, "files.tsv")
    if not os.path.exists(fl):
        sys.exit("no files.tsv yet in " + out)
    files = dict(read_size_list_plain(fl))
    done = read_done(out)
    rows = 0
    for line in open(os.path.join(out, "done.tsv")) if done else []:
        rows += int(line.split("\t")[2])
    failed_path = os.path.join(out, "failed.tsv")
    failed = {l.split("\t")[0] for l in open(failed_path)} - done if os.path.exists(failed_path) else set()
    tb_all = sum(files.values()) / 1e12
    tb_done = sum(files.get(k, 0) for k in done) / 1e12
    print(f"files done: {len(done):,} / {len(files):,}  ({tb_done:.2f} / {tb_all:.2f} TB)")
    print(f"rows kept:  {rows:,}")
    print(f"failed (not yet recovered): {len(failed)}")
    parts = [f for f in os.listdir(os.path.join(out, "tmp")) if f.endswith(".part")]
    print(f"partial downloads waiting to resume: {len(parts)}")
    if args.count_sources:
        n = duckdb.sql(f"SELECT count(DISTINCT source_id) FROM read_parquet('{out}/eb/**/*.parquet')").fetchall()[0][0]
        print(f"distinct sources in output: {n:,}")


def main():
    global LOG_FILE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="output/state folder (keep the same one to resume)")
    ap.add_argument("--ids", help="file with the target source_ids")
    ap.add_argument("--workers", type=int, default=4, help="parallel downloads (default 4)")
    ap.add_argument("--limit-rate", help="curl speed cap PER worker, e.g. 20M (default: none)")
    ap.add_argument("--min-free-gb", type=float, default=20, help="pause if free disk < this (default 20)")
    ap.add_argument("--max-attempts", type=int, default=6, help="non-network errors before a file is marked failed")
    ap.add_argument("--file-list", help="use a 'path<TAB>size' list (e.g. _data_file_sizes.txt) instead of the remote listing")
    ap.add_argument("--regions", help="only these regions, comma separated (for tests)")
    ap.add_argument("--max-files", type=int, help="only the first N files still to do (for tests)")
    ap.add_argument("--duckdb-threads", type=int, default=4)
    ap.add_argument("--memory-limit", help="DuckDB memory limit, e.g. 4GB")
    ap.add_argument("--base-url", default=CDN, help=argparse.SUPPRESS)
    ap.add_argument("--force", action="store_true", help="allow a different id list in an existing --out")
    ap.add_argument("--status", action="store_true", help="print progress of --out and exit")
    ap.add_argument("--count-sources", action="store_true", help="with --status: count distinct sources in output")
    args = ap.parse_args()

    if args.status:
        status(args)
        return
    if not args.ids:
        ap.error("--ids is required")
    if shutil.which("curl") is None:
        sys.exit("curl not found")
    os.makedirs(args.out, exist_ok=True)
    LOG_FILE = os.path.join(args.out, "log.txt")

    def on_signal(signum, frame):
        if stop.is_set():
            log("second signal: exiting now")
            os._exit(1)
        log("stop requested: finishing within seconds, partial downloads are kept "
            "(press Ctrl+C again to quit at once)")
        stop.set()
        with running_lock:
            for p in running:
                p.terminate()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    sys.exit(run(args))


if __name__ == "__main__":
    main()
