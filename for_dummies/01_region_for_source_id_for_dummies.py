#!/usr/bin/env python3
"""
01 -- Which region folder holds the epoch photometry of my star?

    python 01_region_for_source_id_for_dummies.py 1934920562560809728
    python 01_region_for_source_id_for_dummies.py 1934920562560809728 4295806720

No data is downloaded except the list of files (2.6 MB, only the first time).
"""
import sys

from dr4_tools import find_region, hp_address, load_file_list, region_of_path

if len(sys.argv) < 2:
    sys.exit(__doc__)

files = load_file_list()
regions = {region_of_path(p) for p, size in files}
print(f"The epoch photometry has {len(files):,} files in {len(regions):,} region folders.\n")

for arg in sys.argv[1:]:
    source_id = int(arg)

    # Step 1: the HEALPix pixel is hidden in the source_id
    pixel = source_id >> 35
    print(f"source_id        {source_id}")
    print(f"HEALPix pixel    {pixel}   (level 12, NESTED; = source_id // 2**35)")

    # Step 2: write the pixel as an address: face + 12 digits 0..3
    address = hp_address(source_id)
    print(f"address          {address}   (face {address[0]} + 12 sub-pixel digits)")

    # Step 3: the region folder is the folder name the address starts with
    region = find_region(source_id, regions)
    print(f"region           {region}")

    # Step 4: the files in that region (one region can have several sectors)
    in_region = [(p, s) for p, s in files if region_of_path(p) == region]
    sectors = sorted({p.split("/")[2] for p, s in in_region})
    print(f"files            {len(in_region)} files in {', '.join(sectors)}, "
          f"{sum(s for p, s in in_region)/1e9:.1f} GB")
    print(f"first file       {in_region[0][0]}")
    print("-> to find the exact file, run 03_find_file_for_source_id_for_dummies.py\n")
