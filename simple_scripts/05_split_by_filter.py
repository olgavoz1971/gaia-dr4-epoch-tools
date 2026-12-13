#!/usr/bin/env python3
"""
05 -- Split a light-curve VOTable (made by 04) into one VOTable per filter.

    python 05_split_by_filter.py lc_1935008974466198016.vot
    -> lc_1935008974466198016_G.vot  lc_1935008974466198016_Gbp.vot  lc_1935008974466198016_Grp.vot

Which column belongs to which filter is NOT decided here. ESA's PHOTCAL groups
say it: each group (G, BP, RP) lists its columns with <FIELDref>. Each output file
  * keeps that filter's PHOTCAL group and the columns it references,
  * keeps every column that is in no PHOTCAL group (transit_id, the flags;
    also source_id if 04 ran with --keep-columns): ESA does not assign them to
    a filter, so neither do we,
  * drops the other two filters' groups and columns,
  * keeps the rest of the header (TIMESYS, PARAMs such as source_id, the title,
    the TABLE name, descriptions) as it is,
  * keeps ALL rows, also transits without a value in this filter (empty cells),
    so every file has the same transits; the script tells you how many are empty.
The file name suffix is the end of ESA's filterIdentifier (GAIA/GAIA4.Gbp -> Gbp).

Needs the PHOTCAL groups, i.e. a VOTable from 04 made WITHOUT --no-photcal.
The output is TABLEDATA or BINARY2, the same as the input.
"""
import os
import re
import sys
import warnings

import numpy as np
from astropy.io.votable import parse

from dr4_tools import TABLE_CHILD_INDENT, _indent, encode_data

if len(sys.argv) != 2:
    sys.exit(__doc__)
path = sys.argv[1]
text = open(path, encoding="utf-8").read()

# ---- read the table and ESA's PHOTCAL groups (which columns belong to which filter)
with warnings.catch_warnings():
    warnings.simplefilter("ignore")                  # 'Angstrom' warning from ESA's PHOTCAL
    votable = parse(path)
    element = votable.get_first_table()
    table = element.to_table()
groups = [g for g in element.groups if g.name == "PHOTCAL"]
if not groups:
    sys.exit(f"{path} has no PHOTCAL groups: make it with 04 without --no-photcal")

columns_of = {}                                       # filter suffix -> its column names
for g in groups:
    filter_id = next(p.value for p in g.entries if getattr(p, "name", "") == "filterIdentifier")
    suffix = str(filter_id).split(".")[-1]            # 'GAIA/GAIA4.Gbp' -> 'Gbp'
    columns_of[suffix] = {e.ref for e in g.entries if type(e).__name__ == "FieldRef"}

binary = "<BINARY2>" in text
base = os.path.splitext(path)[0]

# ---- the XML text pieces we keep or drop (the header is edited as text, never re-written)
field_re = re.compile(r'[ \t]*<FIELD\b[^>]*?(?:/>|>.*?</FIELD>)[ \t]*\n', re.S)
group_re = re.compile(r'[ \t]*<GROUP\b[^>]*>.*?</GROUP>[ \t]*\n', re.S)
data_re = re.compile(r'[ \t]*<DATA>.*?</DATA>', re.S)


def name_of(xml):
    return re.search(r'\bname="([^"]*)"', xml).group(1)


for suffix, own in columns_of.items():
    other = set().union(*(c for s, c in columns_of.items() if s != suffix))

    # drop the other filters' FIELDs and PHOTCAL groups, keep everything else as it is
    header = field_re.sub(lambda m: "" if name_of(m.group(0)) in other else m.group(0), text)
    header = group_re.sub(lambda m: m.group(0) if own & set(re.findall(r'ref="([^"]+)"', m.group(0)))
                          else "", header)
    header_no_data = data_re.sub("", header)

    keep = [c for c in table.colnames if c not in other]
    sub = table[keep]
    data_block = encode_data(header_no_data, sub, binary)
    out_text = data_re.sub(lambda m: _indent(data_block, TABLE_CHILD_INDENT), header, count=1)

    out = f"{base}_{suffix}.vot"
    with open(out, "w", encoding="utf-8") as f:
        f.write(out_text)

    mag = next((c for c in own if c.endswith("_mag")), None)
    empty = int(np.sum(np.isnan(np.ma.filled(sub[mag], np.nan)))) if mag else 0
    print(f"{out}: {len(keep)} columns, {len(sub)} transits"
          + (f" ({empty} without {mag})" if mag else ""))
