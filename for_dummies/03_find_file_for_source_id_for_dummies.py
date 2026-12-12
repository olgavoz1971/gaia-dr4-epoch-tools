#!/usr/bin/env python3
"""
03 -- Find the exact parquet file (and row group) that holds my star.

    python 03_find_file_for_source_id_for_dummies.py 1934920562560809728

How it works:
  1. source_id -> region folder                          (as in 01)
  2. the files of that region are sorted by source_id; for each file we read
     only the footer (~16 KB) and compare its min/max source_id   (as in 02)
  3. stop at the file whose range contains the star.
Traffic: a few hundred KB at most.
"""
import sys

from dr4_tools import (find_region, load_file_list, read_footer, region_of_path,
                       source_id_range, url_of_path)


def find_file(source_id, verbose=True):
    """Returns (path, url, [row groups]) or None if the star has no epoch photometry.
    A star can sit at the boundary of the 2 row groups and then be in both."""
    files = load_file_list()
    region = find_region(source_id, {region_of_path(p) for p, s in files})
    in_region = sorted(p for p, s in files if region_of_path(p) == region)
    if verbose:
        print(f"region {region}: {len(in_region)} files; reading their footers ...")
    for path in in_region:
        metadata, _ = read_footer(url_of_path(path))
        lo, hi = source_id_range(metadata)
        if verbose:
            print(f"  {path.split('/')[-1]}  {lo} .. {hi}")
        if lo <= source_id <= hi:
            groups = [g for g in range(metadata.num_row_groups)
                      if source_id_range(metadata, g)[0] <= source_id <= source_id_range(metadata, g)[1]]
            return path, url_of_path(path), groups
        if lo > source_id:          # files are in source_id order: we went past it
            break
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    source_id = int(sys.argv[1])
    found = find_file(source_id)
    if found is None:
        print(f"\n{source_id} is inside no file's range: it has no DR4 epoch photometry.")
    else:
        path, url, groups = found
        print(f"\nfound in   {path}")
        print(f"row group  {', '.join(map(str, groups))}")
        print(f"URL        {url}")
        print("Note: the min/max test says the star CAN be in this file; "
              "04 checks that it really is.")
