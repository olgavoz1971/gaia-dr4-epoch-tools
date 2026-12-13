#!/usr/bin/env python3
"""
02 -- Look inside a parquet file without downloading it: read only its footer.

    python 02_parquet_footer.py data/region=3112/sector_002/EpochPhotometry_3112_002_001.parquet
    python 02_parquet_footer.py /path/to/a/local/file.parquet

A path starting with 'data/region=' is read from the ESA server (about 16 KB
of traffic); anything else is treated as a local file.

What you learn:
  * the columns (schema)
  * the number of rows
  * the "row groups": Gaia DR4 files have only 2, each ~100 MB. Inside them
    each column is cut into pages of ~20,000 rows, the smallest unit a reader
    can download: see 06_page_index.py and HOWTO.md, section 4.
  * min/max source_id of each row group (this is how 03 finds a star's file)
"""
import sys

from dr4_tools import read_footer, source_id_range, url_of_path

if len(sys.argv) != 2:
    sys.exit(__doc__)

where = sys.argv[1]
if where.startswith("data/region="):
    where = url_of_path(where)
print(f"file: {where}\n")

metadata, footer_bytes = read_footer(where)

print(f"footer size     {footer_bytes/1e3:.1f} KB  (this is all we read)")
print(f"rows            {metadata.num_rows:,}   (one row = one transit of one star)")
print(f"columns         {metadata.num_columns}")
print(f"row groups      {metadata.num_row_groups}")
lo, hi = source_id_range(metadata)
print(f"source_id       {lo} .. {hi}\n")

print("columns:")
schema = metadata.schema.to_arrow_schema()
print(schema.remove_metadata())
if b"IVOA.VOTable-Parquet.content" in (schema.metadata or {}):
    print("\n(The file also carries VOTable metadata - units and descriptions -")
    print(" which astropy >= 7.0 reads with Table.read(file, format='parquet.votable').)")

print("\nrow groups:")
print(f"{'group':>5} {'rows':>10} {'MB (compressed)':>16}   source_id min .. max")
for g in range(metadata.num_row_groups):
    rg = metadata.row_group(g)
    mb = sum(rg.column(c).total_compressed_size for c in range(rg.num_columns)) / 1e6
    lo, hi = source_id_range(metadata, g)
    print(f"{g:>5} {rg.num_rows:>10,} {mb:>16.1f}   {lo} .. {hi}")

# A row group ends after a fixed number of rows, not at the end of a star. If the
# last source_id of one group is the first of the next, that star is split.
for g in range(metadata.num_row_groups - 1):
    last, first = source_id_range(metadata, g)[1], source_id_range(metadata, g + 1)[0]
    if last == first:
        print(f"\nnote: star {last} is split between row groups {g} and {g + 1}.")
        print("      Selecting it by source_id (DuckDB, our scripts) gives it complete;")
        print("      reading one row group alone gives only part of it.")
    else:
        print(f"\nrow groups {g} and {g + 1}: no star split ({last} | {first})")
