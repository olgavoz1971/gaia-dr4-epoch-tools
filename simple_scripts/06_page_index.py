#!/usr/bin/env python3
"""
06 -- The page index of a parquet file: how finely can a reader skip?

    python 06_page_index.py data/region=3112/sector_002/EpochPhotometry_3112_002_001.parquet
    python 06_page_index.py /path/to/a/local/file.parquet --targets 71

A path starting with 'data/region=' is read from the ESA server (only the
footer and the page index, some tens of KB); anything else is a local file.

Background (official Parquet terms):
  file -> row groups -> column chunks (one column of one row group) -> data pages.
A data page is compressed as one block, so ONE PAGE OF ONE COLUMN is the
smallest piece a reader can download. The "page index" (OffsetIndex) lists, for
every page, its byte position, its size and its first row. pyarrow does not
show it, so this script decodes it itself (a small Thrift "compact protocol"
reader, below).

What you learn:
  * pages per column chunk, rows per page, typical page size
  * the size of one "row slice" (one page of every column)
  * with --targets t: the share of the file a page-level reader must fetch to
    get t stars scattered at random in the file:  1 - exp(-t / row slices).
    One page holds hundreds of stars, and it must be fetched if ANY of them is
    a target. See HOWTO.md, section 4, for choosing a retrieval method.
"""
import argparse
import math
import struct

from dr4_tools import _http_range, url_of_path


# ---- a minimal Thrift compact-protocol reader (enough for parquet metadata) ----
def _varint(b, i):
    result = shift = 0
    while True:
        byte = b[i]
        i += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, i


def _zigzag(n):
    return (n >> 1) ^ -(n & 1)


def _value(b, i, t):
    if t in (1, 2):                       # boolean true / false
        return t == 1, i
    if t == 3:                            # byte
        return b[i], i + 1
    if t in (4, 5, 6):                    # i16, i32, i64
        v, i = _varint(b, i)
        return _zigzag(v), i
    if t == 7:                            # double
        return struct.unpack("<d", b[i:i + 8])[0], i + 8
    if t == 8:                            # binary / string
        n, i = _varint(b, i)
        return b[i:i + n], i + n
    if t in (9, 10):                      # list / set
        head = b[i]
        i += 1
        n, elem = head >> 4, head & 15
        if n == 15:
            n, i = _varint(b, i)
        out = []
        for _ in range(n):
            if elem in (1, 2):
                out.append(b[i] == 1)
                i += 1
            else:
                v, i = _value(b, i, elem)
                out.append(v)
        return out, i
    if t == 12:                           # struct
        return _struct(b, i)
    raise ValueError(f"Thrift type {t} not handled")


def _struct(b, i=0):
    """Decode a Thrift struct into {field id: value}."""
    fields, fid = {}, 0
    while True:
        head = b[i]
        i += 1
        if head == 0:
            return fields, i
        t, delta = head & 15, head >> 4
        if delta:
            fid += delta
        else:
            v, i = _varint(b, i)
            fid = _zigzag(v)
        fields[fid], i = _value(b, i, t)


# ---- reading bytes from a local file or from the server ----
def read_bytes(where, start, length):
    if where.startswith("http"):
        return _http_range(where, f"{start}-{start + length - 1}")
    with open(where, "rb") as f:
        f.seek(start)
        return f.read(length)


def file_size(where):
    if where.startswith("http"):
        import urllib.request
        with urllib.request.urlopen(urllib.request.Request(where, method="HEAD")) as r:
            return int(r.headers["Content-Length"])
    import os
    return os.path.getsize(where)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("file", help="data/region=... (remote) or a local .parquet file")
ap.add_argument("--targets", type=float, help="stars wanted from this file: estimate the share to fetch")
args = ap.parse_args()

where = url_of_path(args.file) if args.file.startswith("data/region=") else args.file
print(f"file: {where}\n")

# The last 8 bytes: footer length (4 bytes) + "PAR1". Then the footer itself.
size = file_size(where)
footer_len = struct.unpack("<i", read_bytes(where, size - 8, 4))[0]
meta, _ = _struct(read_bytes(where, size - 8 - footer_len, footer_len))
# FileMetaData: 3 = num_rows, 4 = row_groups.  RowGroup: 1 = columns, 3 = num_rows.
# ColumnChunk: 3 = meta_data (3 = path_in_schema, 7 = total_compressed_size),
#              4/5 = offset_index offset/length.  OffsetIndex: 1 = page_locations.
# PageLocation: 1 = offset, 2 = compressed_page_size, 3 = first_row_index.

# All offset indexes sit together before the footer: fetch them in one go.
chunks = [cc for rg in meta[4] for cc in rg[1]]
if not all(4 in cc for cc in chunks):
    raise SystemExit("this file has no page index: the smallest readable unit is a column chunk")
lo = min(cc[4] for cc in chunks)
hi = max(cc[4] + cc[5] for cc in chunks)
blob = read_bytes(where, lo, hi - lo)
print(f"{meta[3]:,} rows, {len(meta[4])} row groups; footer {footer_len / 1e3:.0f} KB, "
      f"page index {(hi - lo) / 1e3:.0f} KB\n")

row_slices = 0
for g, rg in enumerate(meta[4]):
    nrows = rg[3]
    print(f"row group {g}: {nrows:,} rows")
    print(f"  {'column':34s} {'pages':>6s} {'rows/page':>10s} {'page KB (median)':>17s} {'chunk MB':>9s}")
    pages_per_column, slice_bytes = [], 0
    for cc in rg[1]:
        name = ".".join(p.decode() for p in cc[3][3])
        locations = _struct(blob, cc[4] - lo)[0][1]
        sizes = sorted(p[2] for p in locations)
        pages_per_column.append(len(locations))
        slice_bytes += sum(sizes) / len(sizes)
        print(f"  {name:34s} {len(locations):6d} {nrows / len(locations):10.0f} "
              f"{sizes[len(sizes) // 2] / 1e3:17.1f} {sum(sizes) / 1e6:9.1f}")
    row_slices += sorted(pages_per_column)[len(pages_per_column) // 2]   # typical column
    print(f"  one row slice (one page of every column): ~{slice_bytes / 1e6:.2f} MB\n")

print(f"row slices in the file: {row_slices}  "
      f"(one star costs ~1 row slice; more if it crosses a page or row-group boundary)")
if args.targets is not None:
    share = 1 - math.exp(-args.targets / row_slices)
    print(f"{args.targets:g} stars scattered in this file -> fetch ~{share * 100:.0f} % of it "
          f"(~{share * size / 1e6:.0f} of {size / 1e6:.0f} MB)")
