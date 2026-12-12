#!/usr/bin/env python3
"""
04 -- Extract the epoch photometry (light curve) of one star into a file.

From the ESA server (finds the file itself; downloads only a few MB):
    python 04_extract_light_curve_for_dummies.py 1934920562560809728

From a parquet file you already have (pure astropy, no network):
    python 04_extract_light_curve_for_dummies.py 1934920562560809728 --file EpochPhotometry_3112_002_001.parquet

Output: lc_<source_id>.ecsv (astropy table, readable with Table.read).
    Use --out name.vot (VOTable) or name.csv to choose another format.
"""
import argparse

from astropy.table import Table

from dr4_tools import add_units, read_footer

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("source_id", type=int)
ap.add_argument("--file", help="local parquet file to read instead of the server")
ap.add_argument("--out", help="output file (default lc_<source_id>.ecsv)")
args = ap.parse_args()
out = args.out or f"lc_{args.source_id}.ecsv"

if args.file:
    # ---- local file: astropy reads the parquet file and keeps only our star.
    # 'filters' lets pyarrow skip row groups whose min/max cannot contain the star.
    table = Table.read(args.file, format="parquet",
                       filters=[("source_id", "==", args.source_id)])
    footer, _ = read_footer(args.file)
else:
    # ---- remote file: first find which file holds the star (see 03) ...
    import importlib
    finder = importlib.import_module("03_find_file_for_source_id_for_dummies")
    found = finder.find_file(args.source_id)
    if found is None:
        raise SystemExit(f"{args.source_id}: no DR4 epoch photometry")
    path, url, groups = found
    # ... then let DuckDB read only the part of that file it needs.
    # DuckDB reads the footer, skips row groups and also the smaller "pages"
    # inside them that cannot contain the star: measured ~5 MB for one star
    # instead of the whole 230 MB file.
    import duckdb
    print(f"\nreading the rows of this star from row group(s) {groups} of {path} ...")
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    df = con.execute(f"SELECT * FROM read_parquet('{url}', hive_partitioning=false) WHERE source_id = {args.source_id}"
                     " ORDER BY transit_id").df()
    table = Table.from_pandas(df)
    footer, _ = read_footer(url)

if len(table) == 0:
    raise SystemExit(f"{args.source_id}: not in this file")

table.sort("transit_id")
add_units(table, footer.metadata)       # units + descriptions stored in the file
fmt = "votable" if out.endswith((".vot", ".xml")) else None
table.write(out, format=fmt, overwrite=True)

print(f"\n{len(table)} transits of source {args.source_id} -> {out}")
print(table["transit_id", "g_obs_time", "g_mag", "bp_mag", "rp_mag"][:5])
