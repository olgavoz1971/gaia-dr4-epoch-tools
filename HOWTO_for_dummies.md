# HOWTO for dummies: Gaia DR4 epoch photometry

No experience with parquet, HEALPix or big downloads needed. Read from top to
bottom; every step has a command you can copy.

> [!NOTE]
> **A light curve can be split between the two row groups of a parquet file.**
> If you select stars by `source_id` (DuckDB, astropy or pyarrow with
> `filters`, all scripts here), you get the whole light curve and **need not
> worry**. It matters only for code that processes row groups one by one
> (e.g. `read_row_group(0)`): in 9 of the 10 two-group files we checked, the
> star at the boundary has part of its transits in each group (example: source
> 1935008974466198016, 60 + 137 transits). Files do not split stars (checked on
> the 44 files of region 3112).

---

## 0. What is what (2 minutes)

| Word | What it means here |
|---|---|
| **epoch photometry** | the light curve: one row per time Gaia looked at a star (a *transit*), with G, BP, RP flux and magnitude |
| **source_id** | the Gaia number of a star, e.g. `1934933417400925056` |
| **parquet file** | a compressed table file. ESA publishes DR4 epoch photometry as **33,470 parquet files, ~7 TB in total** |
| **region** | a patch of sky. Files are stored in folders `region=3112/` etc. The name is computed from the source_id (step 2) |
| **sector** | a region with many stars is split into `sector_001`, `sector_002`, ... (max 34 files each). Just numbering |
| **footer** | the small "table of contents" at the end of every parquet file (~16 KB): columns, row count, min/max source_id |
| **row group** | a big block inside a parquet file. DR4 files have 2 of them, ~100 MB each |

Where the files are (open it in a browser to look around):
`https://cdn.gea.esac.esa.int/Gaia/gdr4/Photometry/EpochPhotometry/`

---

## 0b. Two ways to get epoch data: DataLink (one star) and parquet (everything)

**DataLink** is ESA's service for the per-source products of Gaia DR4: you give
a `source_id` and a product type (`RETRIEVAL_TYPE`) and get a VOTable back.
DR4 has many kinds of epoch data. The retrieval types that astroquery 0.4.12
knows for DR4 (`astroquery.gaia.conf.VALID_DATALINK_RETRIEVAL_TYPES`):

| epoch data | other per-source products |
|---|---|
| `EPOCH_PHOTOMETRY` — **the one this repository is about** | `MEAN_SPECTRUM_XP`, `MEAN_SPECTRUM_XP_GRAVLENS` |
| `EPOCH_PHOTOMETRY_CCD` | `MEAN_SPECTRUM_RVS` |
| `EPOCH_PHOTOMETRY_CROWDED_FIELD` | `MCMC_GSP_PHOT`, `MCMC_MSC` |
| `EPOCH_ASTROMETRY`, `EPOCH_ASTROMETRY_BRIGHT`, `EPOCH_ASTROMETRY_CROWDED_FIELD` | `CROWDED_FIELD_IMAGE`, `RESIDUAL_IMAGE` |
| `EPOCH_SPECTRUM_XP`, `EPOCH_SPECTRUM_XP_SSO`, `EPOCH_SPECTRUM_XP_CROWDING` | |
| `EPOCH_SPECTRUM_RVS` | |
| `EPOCH_PARAMETERS_RVS_SINGLE`, `EPOCH_PARAMETERS_RVS_DOUBLE` | |
| `EPOCH_FLAGS_VARI`, `EPOCH_FLAGS_NSS` | |
| `EPOCH_IMAGE` | |

What each product contains: see the Gaia DR4 documentation. Not every source
has every product: the links service below tells you which ones it has.

**Which products exist for my star?** Ask the DataLink "links" service; it
answers with a VOTable (IVOA DataLink `links-1.0`) listing them, each with a
ready-to-use `access_url`:
```bash
curl "https://gea.esac.esa.int/data-server/datalink/links?ID=Gaia+DR4+4295806720&RELEASE=Gaia+DR4" -o links_4295806720.xml
```
For source 4295806720 it listed 10 products (2026-12-07), with ESA's descriptions:

| RETRIEVAL_TYPE | ESA's description |
|---|---|
| `EPOCH_PHOTOMETRY` | Epoch photometry |
| `EPOCH_PHOTOMETRY_CCD` | Epoch photometry CCDs |
| `EPOCH_ASTROMETRY` | Epoch astrometry |
| `EPOCH_SPECTRUM_XP` | XP epoch spectra |
| `EPOCH_SPECTRUM_XP_CROWDING` | XP epoch crowding |
| `EPOCH_SPECTRUM_RVS` | RVS epoch spectra |
| `EPOCH_PARAMETERS_RVS_SINGLE` | RVS epoch data single |
| `EPOCH_IMAGE` | Epoch images |
| `MEAN_SPECTRUM_XP` | XP mean spectra |
| `MCMC_GSP_PHOT` | MCMC GSP-Phot |

All are VOTables (`application/x-votable+xml`), linked by `SOURCE_ID`. Other
sources can have other products (see the full list above).

**The epoch photometry of one star** (this worked on 2026-12-08: a VOTable with
the light curve, ESA's units, UCDs and the PHOTCAL groups):
```bash
curl "https://gea.esac.esa.int/data-server/data?ID=Gaia+DR4+1936512041221649536&RETRIEVAL_TYPE=EPOCH_PHOTOMETRY&LINKING_PARAMETER=SOURCE_ID" -o AA_epoch.xml
```
Another epoch product: change `RETRIEVAL_TYPE`, e.g. `EPOCH_PHOTOMETRY_CCD`.

**For many stars, use the parquet files instead.** DataLink gives one star per
request (~30 s each in our tests) and was often unavailable (HTTP 500). ESA also
publishes the whole epoch photometry as 33,470 parquet files on its CDN:

| | DataLink | parquet files (this repository) |
|---|---|---|
| amount | one star per request | everything (~7 TB), or any star in seconds |
| annotation | VOTable with PHOTCAL groups | VOTable header in each file, **without PHOTCAL** |
| availability | was often down during our work | CDN, always up so far |

Our scripts read the parquet files and, as a documented last resort, add
the PHOTCAL groups copied from a DataLink response (see step 5).

**Many stars, not all?** It depends on how many stars per file you need.
A file is read in "pages" of ~20,000 rows (hundreds of stars each), and a
page must be downloaded if *any* of its stars is needed. A few stars per file:
read just their pages (cheap). Hundreds per file: download whole files.
Numbers and a table for choosing: HOWTO.md, section 4.

---

## 1. Install (once)

You need Linux (or macOS), Python 3.10 or newer, and `curl`.

```bash
cd gaia_dr4_epoch_tools
python3 -m venv .venv                 # a private Python just for this project
source .venv/bin/activate             # do this in every new terminal
pip install -r requirements.txt       # astropy, pyarrow, duckdb, pandas
```

---

## 2. Which region is my star in?

```bash
cd simple_scripts
python 01_region_for_source_id.py 1934933417400925056
```
You see the HEALPix pixel hidden in the source_id, the region (`3112`) and how
many files that region has. Only the file list (2.6 MB) is downloaded, once.

How it works: `source_id // 2**35` is the HEALPix pixel of the star. The pixel
written as "face + 12 digits 0-3" starts with the region name. Details:
[docs/gaia_dr4_epoch_photometry_healpix.md](docs/gaia_dr4_epoch_photometry_healpix.md).

---

## 3. Look inside a parquet file without downloading it

```bash
python 02_parquet_footer.py data/region=3112/sector_002/EpochPhotometry_3112_002_001.parquet
```
Reads only the footer (16 KB of a 233 MB file) and prints the 23 columns, the
number of rows (3.75 million), the 2 row groups and their source_id ranges.
Works on a local file too: give its path.

Want to go one level deeper? `06_page_index.py` shows the **pages**: each
column is cut into pages of ~20,000 rows, and one page is the smallest piece
a program can download. With `--targets 50` it estimates how much of the file
you must download to get 50 stars from it (HOWTO.md, section 4).

> [!NOTE]
> In most files one star has its light curve split between the 2 row groups;
> the script prints its source_id. Our scripts and DuckDB read it complete.

---

## 4. Which file holds my star?

```bash
python 03_find_file_for_source_id.py 1934933417400925056
```
It reads the footers of the region's files one by one (they are sorted by
source_id) and stops at the file whose range contains the star. Traffic: a few
hundred KB.

---

## 5. Get the light curve of one star

```bash
python 04_extract_light_curve.py 1934933417400925056
```
Result: **`lc_1934933417400925056.vot`, a VOTable annotated as the Gaia team
ships it**:
* the header ESA stored inside the parquet file, kept **exactly** as it is
  (time system, RELEASE and CITATION params, unit, UCD and description for
  every column), except that the file names its star, as DataLink does:
  `source_id` and `solution_id` are PARAMs instead of columns (ESA's own
  description and UCD, plus the value), the title is "Gaia DR4 <source_id>
  epoch photometry" and the table is called "Epoch photometry for Gaia DR4
  <source_id>". `--keep-columns` leaves ESA's header without these changes;
* the **PHOTCAL** groups (filter, zero-point flux, magnitude system, wavelength
  for G, BP, RP). These are **not in the parquet files**; they come from ESA's
  DataLink service, copied word for word (file
  `photcal_borrowed_from_datalink_gdr4.xml` says exactly from where). We do
  not write or correct them. Don't want them? Add `--no-photcal`.

Note: PHOTCAL describes the magnitude system (how to turn `g_mag` into Jy).
It does **not** tell how `g_flux` [e-/s] was turned into `g_mag`; that
calibration is not published in either file. Only ~4–7 MB is downloaded
(DuckDB reads just the pieces of the file around the star) **if your DuckDB is
2.0 or newer**, which needs Python 3.11 or newer (see the Addition at the
end). With an older DuckDB (e.g. 1.5.6, what Python 3.10 gets) it still works,
but downloads a whole row group: ~100–135 MB per star. `--binary` writes the data as BINARY2 (2.5x smaller).
Other formats only if you must: `--out lc.ecsv` or `--out lc.csv` (units kept,
UCDs and params lost).

Already have the parquet file? Then no network at all:
```bash
python 04_extract_light_curve.py 1934933417400925056 --file EpochPhotometry_3112_002_001.parquet
```

Open it in Python:
```python
from astropy.table import Table
lc = Table.read("lc_1934933417400925056.vot")
print(lc["g_obs_time", "g_mag"])
print(lc["g_mag"].unit, lc["g_mag"].meta["ucd"], lc["g_mag"].description)
# quick plot (pip install matplotlib):
import matplotlib.pyplot as plt
plt.plot(lc["g_obs_time"], lc["g_mag"], "."); plt.gca().invert_yaxis(); plt.show()
```

---

## 5b. One VOTable per filter (G, BP, RP)

```bash
python 05_split_by_filter.py lc_1934933417400925056.vot
# -> lc_1934933417400925056_G.vot, ..._Gbp.vot, ..._Grp.vot
```
Which column belongs to which filter is not our guess: ESA's PHOTCAL groups
list each filter's columns. Every file keeps its own PHOTCAL group and columns,
plus the columns that ESA puts in no group (transit_id, flags). The
header stays as it is, and all transits are kept, also those without a value in
that filter (the script tells you how many). Needs a VOTable from step 5 made
without `--no-photcal`.

---

## 6. Light curves of ALL eclipsing binaries (the big job)

2.39 million EBs are spread over every one of the 33,470 files, so every file
must be downloaded once (~7 TB). The script keeps only the EB rows (~20-40 GB)
and deletes each file right after. **Use a computer with fast internet**: at
80 MB/s it takes ~23 hours; at 2 MB/s it would take ~47 days.

```bash
cd bulk
bash get_eb_ids.sh                    # 0.4 GB, makes VariEclipsingBinary/eb_ids.parquet

# test with 3 files first (~1 minute on a fast line)
python eb_epoch_download.py --ids VariEclipsingBinary/eb_ids.parquet --out ~/gdr4_eb --max-files 3

# the real run, inside tmux so it survives closing the terminal
tmux new -s gaia
bash run_until_done.sh --ids VariEclipsingBinary/eb_ids.parquet --out ~/gdr4_eb
#   leave tmux running: Ctrl+B, then D        come back: tmux attach -t gaia
```
`run_until_done.sh` runs `eb_epoch_download.py` in batches of 1000 files
(~230 GB) and restarts it automatically: after each batch, and also if it is
killed (for example "Killed" when the computer runs out of memory). It stops
when everything is done, or when you press Ctrl+C once.

Check progress (from any terminal):
```bash
python eb_epoch_download.py --out ~/gdr4_eb --status
```

Stop: Ctrl+C **once**, wait a few seconds. **Continue: run the same command again**
- finished files are skipped, half-downloaded files are continued.
Internet gone for an hour? The script waits and continues by itself.

The result: `~/gdr4_eb/eb/region=*/sector_*/*_eb.parquet`. Like ESA's files,
each one is **VOTable-Parquet**: the data in parquet, plus ESA's complete
VOTable header (params, units, UCDs, descriptions) in the footer. astropy reads
it as a VOTable:
```python
from astropy.table import Table
t = Table.read("EpochPhotometry_3112_002_001_eb.parquet", format="parquet.votable")
print(t["g_flux"].unit, t["g_flux"].meta["ucd"])
```
`format="parquet.votable"` needs **astropy 7.0 or newer**, which needs
**Python 3.11 or newer** (error with older astropy: *No reader defined for
format 'parquet.votable'*). On Python 3.10, read it as plain parquet and copy
the units and descriptions from the header with our helper (run it from
`simple_scripts/`):
```python
import pyarrow.parquet as pq
from astropy.table import Table
from dr4_tools import add_units
f = "EpochPhotometry_3112_002_001_eb.parquet"
t = add_units(Table.read(f, format="parquet"), pq.read_schema(f).metadata)
print(t["g_flux"].unit, t["g_flux"].description)
```
Started your run with an older version of the script (before December 12,
2026)? Then your files lack that header. Add it afterwards, no download needed:
```bash
python add_votable_header.py --out ~/gdr4_eb
```

Count everything at once (DuckDB is fastest for millions of rows):
```python
import os, duckdb
files = os.path.expanduser("~/gdr4_eb/eb/**/*.parquet")      # DuckDB does not understand ~ itself
duckdb.sql(f"SELECT count(*), count(DISTINCT source_id) FROM read_parquet('{files}')").show()
```

**One VOTable per star, like DataLink gives it.** Turn the parquet output into
one light-curve VOTable per star (all filters in one table, ESA's header, the
PHOTCAL groups borrowed from DataLink, source_id and solution_id as PARAMs,
title "Gaia DR4 <source_id> epoch photometry", table name "Epoch photometry
for Gaia DR4 <source_id>"). The parquet files are only
read, not changed:
```bash
python eb_parquet_to_votables.py --in ~/gdr4_eb --out ~/gdr4_eb_votables --max-files 20   # test
python eb_parquet_to_votables.py --in ~/gdr4_eb --out ~/gdr4_eb_votables                  # all
```
-> `~/gdr4_eb_votables/region=R/sector_S/lc_<source_id>.vot`. For all EBs:
2.4 million files, ~85 GB, ~3 hours on 8 CPUs; it can be stopped (Ctrl+C) and
rerun, finished files are skipped. Check that the disk has room for that many
files: `df -h ~` and `df -i ~` (free "inodes" = how many files still fit).

When it has finished, you can make the folders simpler: the "sector" folders
mean nothing on the sky, the region folders do (each region is a patch of sky).
```bash
bash flatten_votables.sh ~/gdr4_eb_votables --dry-run   # only shows what it would do
bash flatten_votables.sh ~/gdr4_eb_votables             # region=3112/sector_002/lc_*.vot -> region_3112/lc_*.vot
```

---

## 7. Little things that confuse everybody

* **`python -c "import duckdb; duckdb.sql('SELECT ...')"` prints nothing.**
  Add `.show()` at the end: `duckdb.sql("SELECT ...").show()`.
* **`df` shows strange big numbers.** They are 1 KB blocks. Use `df -h` for GB/TB.
* **Ctrl+C does not stop my own threaded script.** Python waits for its threads.
  Press `Ctrl+\` or run `pkill -f script_name.py` from another terminal.
  (`eb_epoch_download.py` handles Ctrl+C properly.)
* **Different stars have very different numbers of points.** That is Gaia's
  scanning law: some parts of the sky were observed much more often.
* **One star can be split between the 2 row groups of a file.** Example: star
  `1935008974466198016` in `EpochPhotometry_3112_002_001.parquet`:

  | | rows of this star | where | g_obs_time (d) |
  |---|---|---|---|
  | row group 0 | 60 | its last 60 rows | 1690.65 – 2476.01 |
  | row group 1 | 137 | its first 137 rows | 2476.08 – 3661.64 |

  The writer ends a row group after a fixed number of rows (here 2,150,100),
  not at the end of a star, and rows are sorted by source_id then time, so the
  light curve is cut in time. **Selecting by source_id over the whole file is
  always fine** (all our scripts, DuckDB, astropy `filters=`). Only code that
  reads one row group at a time (`ParquetFile.read_row_group(0)`) would see half
  a light curve. Files never split a star: each file starts with a new source_id.
  See it yourself: `python 03_find_file_for_source_id.py 1935008974466198016`
  answers "row group 0, 1".
* **ESA's parquet files are VOTables in disguise.** The footer of every DR4
  parquet file holds a full VOTable header without data (IVOA "VOTable-Parquet").
  Read a parquet file with `Table.read(f, format="parquet.votable")` (astropy
  ≥ 7.0) and you get units, UCDs and descriptions; plain `format="parquet"`
  loses them.
* **Column names from Gaia DR3 do not work.** DR4 uses `g_obs_time`, `g_flux`,
  `g_flux_error` (DR3: `g_transit_time`, `g_transit_flux`, ...).
* **The ESA DataLink service** (`gea.esac.esa.int/data-server`) gives one star
  at a time, ~30 s each, and was often down during our tests. The CDN parquet
  files are the reliable way.

---

## Addition: pictures of a star (epoch images and residual images)

Gaia does not take ordinary images. On each transit it reads out only small
windows around a star: one on the Sky Mapper (SM) and one on each of the 9
Astrometric Field CCDs (AF1 ... AF9). DataLink gives these windows as
`EPOCH_IMAGE`. Tested on 2026-12-18 with star 5143716644019314304.

**Quick look: one picture of all windows** (needs `pip install matplotlib`):
```bash
cd simple_scripts
python 08_epoch_images_overview.py 5143716644019314304
# -> epoch_image_5143716644019314304.xml   (the DataLink VOTable, kept)
#    epoch_images_5143716644019314304.png  (75 rows = transits, 10 columns = CCDs)
```
Each row is one transit, in time order, labelled with the scan angle (PA).
Each window is drawn at its true size on the sky: along-scan (AL) horizontal,
across-scan (AC) vertical. Brightness is a log scale, separately per window:
good for shapes, not for comparing fluxes.

**For ds9: one cube per CCD**
```bash
python 07_epoch_images_to_fits.py --file epoch_image_5143716644019314304.xml --cube AF5
ds9 epoch_images_5143716644019314304_AF5.fits      # then Frame > Cube: step through the transits
```
The cube has one slice per transit (here 75 x 18 x 12). Its `TRANSITS` table
gives, per slice, the transit_id, scan angle, background, sample sizes and flags.
Without `--cube`, 07 writes every window as its own image HDU
(`T007_AF3` = transit 7, CCD AF3): good for scripts, too many for ds9.

Things that surprise:
* **The star looks stretched vertically.** That is diffraction, not the field
  of view. A star's image cannot be sharper than about lambda/D, separately in
  each direction, where D is the width of the mirror in that direction. Gaia's
  primary mirrors are rectangular, 1.45 m along-scan x 0.5 m across-scan, so
  with lambda ~ 0.7 um the image is ~0.1" wide along-scan but ~0.29" across-scan:
  about 3x wider across-scan (a round mirror would give a round star). Gaia
  wants the sharp direction along-scan, where it measures positions. The pixels
  follow the same ratio: 10 x 30 um, i.e. 59 x 177 mas in AF2-AF9.
* **The windows are tiny.** An AF window is about 1" x 2" (18 x 12 samples);
  the SM window is wider along-scan (about 4.7"), so a near neighbour can show
  up in SM only.
* **The picture rotates from transit to transit.** The scan direction changes
  (PA), and there is no WCS in the files: the scripts copy ESA's values, they
  do not invent a sky grid.
* **Some windows are missing** (e.g. no AF9 in 9 of the 75 transits), and some
  transits have no geometry in DataLink (no PA, no sample sizes).

**Residual image** (one combined image per star, not per transit): what is
left after the star model is subtracted, combined from all transits on a
3" x 3" sky grid. The plain request fails; add `FORMAT=FITS` and
`DATA_STRUCTURE=DATAMODEL_STANDARD`, which ESA's error message asks for:
```bash
curl -L -o residual_5143716644019314304.fits "https://gea.esac.esa.int/data-server/data?ID=Gaia+DR4+5143716644019314304&RETRIEVAL_TYPE=RESIDUAL_IMAGE&LINKING_PARAMETER=SOURCE_ID&FORMAT=FITS&DATA_STRUCTURE=DATAMODEL_STANDARD"
ds9 -multiframe residual_5143716644019314304.fits
```
A FITS file with 4 images of 102 x 102 pixels (0.03" each), with a WCS:
`FLUX_MAP` (the residuals: pits and bumps are normal, a perfect fit would be
zero), `FLUX_ERROR_MAP` (looks most like a star, because the noise follows the
star's light), `N_OBS_MAP` and `SEGREGATION_MASK`. Not every star has a
residual image: the links service tells you.

---

## Addition: a newer Python on an old computer (with `uv`)

`Table.read(f, format="parquet.votable")` needs astropy 7.0 or newer, which
needs Python 3.11 or newer. Ubuntu 22.04, for example, comes with Python 3.10
only. You do not have to touch the system Python (and you should not:
Ubuntu's own tools depend on it). `uv` downloads a ready-made Python into your
home folder, no root needed:

```bash
source .venv/bin/activate              # any existing venv, just to get the tool
pip install uv
uv python install 3.12                 # downloads Python 3.12 into ~/.local/share/uv/python/
uv venv --python 3.12 .venv312         # a NEW venv with it; the old .venv stays as it is
deactivate

source .venv312/bin/activate
uv pip install -r requirements.txt     # in a uv venv: "uv pip", plain pip is not there
python -c "import sys, astropy; print(sys.version.split()[0], astropy.__version__)"
```

Good to know:
* The new Python does **not** appear in `/usr/bin` and is not called
  `python3.12` on your PATH: you use it through the venv (`python` inside
  `.venv312`). `uv python list --only-installed` shows where it is.
* A venv cannot be "upgraded" to another Python: you make a new one.
* The download (~30 MB) comes from GitHub, so the computer must reach github.com.

Tested on 2026-12-13 on a virtual server with Ubuntu 22.04.5 (system Python
3.10.12): Python 3.12.16 + astropy 8.0.3, and `format="parquet.votable"` read
an output file of the bulk run with units, UCDs and descriptions.
