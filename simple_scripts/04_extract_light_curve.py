#!/usr/bin/env python3
"""
04 -- Extract the epoch photometry (light curve) of one star into a file.

From the ESA server (finds the file itself; downloads only a few MB):
    python 04_extract_light_curve.py 1934920562560809728

From a parquet file you already have (pure astropy, no network):
    python 04_extract_light_curve.py 1934920562560809728 --file EpochPhotometry_3112_002_001.parquet

Output: lc_<source_id>.vot -- a VOTable annotated as the Gaia team ships it:
  * header = the VOTable stored in the parquet footer, kept byte for byte
    (TIMESYS, PARAMs, FIELDs with unit, UCD, utype, description);
  * PHOTCAL groups (G, BP, RP: filter id, zero-point flux, magnitude system,
    wavelength) BORROWED from ESA's DataLink service, because the parquet files
    do not contain them. Not invented, not corrected by us: copied verbatim from
    a DataLink response, see photcal_borrowed_from_datalink_gdr4.xml for the
    exact source. Use --no-photcal for a VOTable with parquet metadata only.
  * like a DataLink response, the star is named in the file itself:
    source_id (and solution_id, if the same in all rows) as PARAMs instead of
    columns -- ESA's FIELD turned into a PARAM in place: name, datatype, UCD and
    description stay ESA's, only value="..." is added; a title
    <DESCRIPTION>Gaia DR4 <source_id> epoch photometry</DESCRIPTION>; and the
    TABLE name "Epoch photometry for Gaia DR4 <source_id>" instead of ESA's
    "epoch_photometry". --keep-columns: ESA's header without these three changes.
  Read it with astropy:  Table.read("lc_<source_id>.vot")  (columns, units, UCDs)
  or astropy.io.votable.parse(...) to see the PARAMs, TIMESYS and GROUPs too.
  Other formats if you must: --out name.ecsv or name.csv (units kept, the rest lost).
"""
import argparse

from astropy.table import Table

from dr4_tools import add_units, read_footer, write_votable

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("source_id", type=int)
ap.add_argument("--file", help="local parquet file to read instead of the server")
ap.add_argument("--out", help="output file (default lc_<source_id>.vot)")
ap.add_argument("--binary", action="store_true", help="VOTable data as BINARY2 (smaller, not human-readable)")
ap.add_argument("--no-photcal", action="store_true",
                help="do not add the PHOTCAL groups borrowed from DataLink (parquet metadata only)")
ap.add_argument("--keep-columns", action="store_true",
                help="keep source_id and solution_id as columns, no title, ESA's TABLE name")
args = ap.parse_args()
out = args.out or f"lc_{args.source_id}.vot"

if args.file:
    # ---- local file: astropy reads the parquet file and keeps only our star.
    # 'filters' lets pyarrow skip row groups whose min/max cannot contain the star.
    table = Table.read(args.file, format="parquet",
                       filters=[("source_id", "==", args.source_id)])
    footer, _ = read_footer(args.file)
else:
    # ---- remote file: first find which file holds the star (see 03) ...
    import importlib
    finder = importlib.import_module("03_find_file_for_source_id")
    found = finder.find_file(args.source_id)
    if found is None:
        raise SystemExit(f"{args.source_id}: no DR4 epoch photometry")
    path, url, groups = found
    # ... then let DuckDB read only the part of that file it needs.
    # DuckDB reads the footer, skips row groups and, from DuckDB 2.0 on, also
    # the smaller "pages" inside them that cannot contain the star: measured
    # 3.7-6.8 MB for one star instead of the whole 230 MB file. DuckDB 1.5.x
    # (all you get on Python 3.10) reads the whole row group: ~100-135 MB.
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
if out.endswith((".vot", ".xml")):
    named = {}
    if not args.keep_columns:            # the star named in the file, as DataLink does
        params = ("source_id",)
        if len(set(table["solution_id"].tolist())) == 1:
            params += ("solution_id",)
        named = dict(as_params=params,
                     title=f"Gaia DR4 {args.source_id} epoch photometry",
                     table_name=f"Epoch photometry for Gaia DR4 {args.source_id}")
    write_votable(table, footer.metadata, out, binary=args.binary,   # ESA's header, verbatim,
                  photcal=not args.no_photcal, **named)               # + DataLink PHOTCAL
else:
    add_units(table, footer.metadata)     # units + descriptions for ECSV/CSV
    table.write(out, overwrite=True)

print(f"\n{len(table)} transits of source {args.source_id} -> {out}")
print(table["transit_id", "g_obs_time", "g_mag", "bp_mag", "rp_mag"][:5])
