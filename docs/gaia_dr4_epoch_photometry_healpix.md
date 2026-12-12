# From Gaia DR4 `source_id` to an Epoch Photometry Parquet region

## The basic idea

A Gaia `source_id` encodes a HEALPix pixel index at level 12 in the
NESTED scheme. We can extract that index directly from the ID, without
first converting the source position to right ascension and declination.

The workflow is:

1.  Extract the level-12 HEALPix pixel index from the Gaia ID.
2.  Extract its base-face number to get a very rough idea of the sky
    region.
3.  Convert the pixel index into a hierarchical HEALPix address.
4.  Match that address against the region names used in the Gaia DR4
    Epoch Photometry Parquet directory.

## 1. Extract the HEALPix pixel and face from a Gaia ID

``` python
source_id = 1934920562560809728

# Extract the HEALPix level-12 NESTED pixel index
hp = source_id >> 35

# Each of the 12 base faces contains 4**12 level-12 pixels
face = hp // (4**12)

# Pixel index within that face
ipix = hp % (4**12)

print(hp)    # 56313600
print(face)  # 3
print(ipix)  # 5981952
```

The operations mean:

-   `source_id >> 35` shifts the ID 35 bits to the right. This removes
    the lower 35 bits and leaves the encoded HEALPix index.
-   `4**12` is the number of level-12 pixels inside one base face.
-   Integer division (`//`) gives the face number, from 0 to 11.
-   Modulo (`%`) gives the pixel index within that face.

In other words:

\[ hp = face `\times 4`{=tex}\^{12} + ipix \]

For this example:

\[ 56,313,600 = 3 `\times 16`{=tex},777,216 + 5,981,952 \]

## 2. Get a rough idea of the sky region

HEALPix starts with 12 equal-area base faces. Each face is subdivided
into four children at every subsequent level.

A very coarse orientation is:

  Face numbers   General sky region
  -------------- --------------------
  0--3           Northern polar cap
  4--7           Equatorial belt
  8--11          Southern polar cap

Our face is `3`, so the source lies in one of the four northern polar
base faces.

The face number gives only a broad location. It does not identify the
source's precise position within that face.

## 3. Convert the pixel index into a hierarchical address

Within a face, the level-12 pixel index ranges from `0` to `4**12 - 1`.

Because each HEALPix pixel has four children, the index can be
represented by 12 base-4 digits. Each digit is one of `0`, `1`, `2`, or
`3` and identifies a child at the next subdivision level.

For our example:

``` text
face = 3
ipix = 5981952
base-4 representation = 112310130000
```

The hierarchical address is the face number followed by those 12 base-4
digits:

``` text
3112310130000
```

Python implementation:

``` python
import numpy

def hp_string(source_id):
    hp = source_id >> 35

    face = hp // (4**12)
    ipix = hp % (4**12)

    # One face digit followed by 12 base-4 digits
    return format(face, 'X') + numpy.base_repr(ipix, base=4).zfill(12)

print(hp_string(1934920562560809728))
# 3112310130000
```

The `zfill(12)` is important: it keeps the within-face address at
exactly 12 digits, including any leading zeroes.

## 4. Match the address to a Parquet region

The Epoch Photometry Parquet files are organised into hierarchical
HEALPix regions. A region name corresponds to a prefix of the full
level-12 address.

For example, suppose the available region names include:

``` text
31
311
3112
312
32
```

Our address is:

``` text
3112310130000
```

It starts with `31`, `311`, and `3112`. The most specific available
matching region is therefore `3112`.

The important rule is to select the **longest matching prefix**, not
simply the first match. A set has no guaranteed iteration order, so
using `next()` over a set could return a less specific parent region.

``` python
def find_region(source_id, regions):
    address = hp_string(source_id)

    matches = [
        region for region in regions
        if address.startswith(region)
    ]

    if not matches:
        raise ValueError(f"No matching region for source_id={source_id}")

    return max(matches, key=len)
```

Here, `regions` is the set of region names obtained from the actual
Parquet file listing.

For example, if the listing contains a region named `3112`, the function
returns `3112` for this source.

## 5. The complete workflow

``` text
Gaia source_id
      |
      | shift right by 35 bits
      v
HEALPix level-12 NESTED pixel index
      |
      +---- integer division by 4**12 ----> base face (0–11)
      |
      +---- modulo 4**12 -----------------> pixel within the face
                                                |
                                                | convert to base 4
                                                v
                                  face + 12 base-4 digits
                                                |
                                                | longest matching prefix
                                                v
                                   Parquet region name
```

## Why this is useful for bulk retrieval

> **Note (added after measuring):** for single stars or small samples this
> saves a lot. For all 2.39 M eclipsing binaries it does not: every one of the
> 1,788 regions (and every file) contains EBs, so every file must be read
> once anyway — see `bulk/eb_epoch_download.py` and `HOWTO.md`. Also, in DR4
> the regions never nest, so exactly one region matches each source_id.

For a list of Gaia DR4 eclipsing binaries, the same calculation can be
applied to every `source_id`:

1.  Calculate the hierarchical address for each source.
2.  Find the matching Parquet region for each address.
3.  Collect the unique region names.
4.  Download the corresponding Parquet files only once per region.

This avoids downloading the entire Epoch Photometry collection when only
a selected set of Gaia sources is needed. It also avoids having to
perform a separate sky-coordinate-to-HEALPix conversion, because the
HEALPix index is already encoded in the Gaia `source_id`.

**Important:** the region-prefix matching relies on the actual directory
naming convention used by the Parquet collection. The example region
names above are illustrative; use the region names from the real file
listing. The method identifies the region to inspect; it does not itself
retrieve or filter the measurements inside the Parquet file.
