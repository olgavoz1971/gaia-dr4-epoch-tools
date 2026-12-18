# HOWTO: Gaia DR4 epoch photometry — technical notes

For a gentle start read [HOWTO_for_dummies.md](HOWTO_for_dummies.md). This file
collects the facts the scripts rely on, with how each was established.

## 1. Where the data is

| What | URL |
|---|---|
| File bytes (CDN) | `https://cdn.gea.esac.esa.int/Gaia/gdr4/Photometry/EpochPhotometry/data/...` |
| File list + sizes | `https://cdn.gea.esac.esa.int/Gaia/gdr4/Photometry/EpochPhotometry/_data_file_sizes.txt` (2.6 MB, tab-separated) |
| Programmatic listing (S3-style XML) | `https://gaia-dr4.eu-1.cdn77-storage.com/?prefix=Gaia/gdr4/...&delimiter=/` — pages of 1000 keys, `IsTruncated`, continue with `marker=<last key>` |
| Eclipsing binaries table | `https://cdn.gea.esac.esa.int/Gaia/gdr4/Variability/VariEclipsingBinary/` (1,788 files, 0.40 GB, `_MD5SUM.txt`) |
| DataLink, one product of one source | `https://gea.esac.esa.int/data-server/data?ID=Gaia+DR4+<source_id>&RETRIEVAL_TYPE=<type>&LINKING_PARAMETER=SOURCE_ID` (worked 2026-12-08 for `EPOCH_PHOTOMETRY`: BINARY2 VOTable incl. PHOTCAL) |
| DataLink, list of a source's products | `https://gea.esac.esa.int/data-server/datalink/links?ID=Gaia+DR4+<source_id>&RELEASE=Gaia+DR4` (worked 2026-12-07; DataLink `links-1.0` VOTable with `access_url`, `semantics`, `description`, `content_type` per product) |

DR4 retrieval types known to astroquery 0.4.12 (`conf.VALID_DATALINK_RETRIEVAL_TYPES`):
EPOCH_PHOTOMETRY, EPOCH_PHOTOMETRY_CCD, EPOCH_PHOTOMETRY_CROWDED_FIELD,
EPOCH_ASTROMETRY, EPOCH_ASTROMETRY_BRIGHT, EPOCH_ASTROMETRY_CROWDED_FIELD,
EPOCH_SPECTRUM_XP, EPOCH_SPECTRUM_XP_SSO, EPOCH_SPECTRUM_XP_CROWDING,
EPOCH_SPECTRUM_RVS, EPOCH_PARAMETERS_RVS_SINGLE, EPOCH_PARAMETERS_RVS_DOUBLE,
EPOCH_FLAGS_VARI, EPOCH_FLAGS_NSS, EPOCH_IMAGE, MEAN_SPECTRUM_XP,
MEAN_SPECTRUM_XP_GRAVLENS, MEAN_SPECTRUM_RVS, MCMC_GSP_PHOT, MCMC_MSC,
CROWDED_FIELD_IMAGE, RESIDUAL_IMAGE (linking parameters: SOURCE_ID, TRANSIT_ID, IMAGE_ID).
The links service listed 10 of them for source 4295806720 (all with
`LINKING_PARAMETER=SOURCE_ID`, all VOTable): EPOCH_PHOTOMETRY,
EPOCH_PHOTOMETRY_CCD, EPOCH_ASTROMETRY, EPOCH_SPECTRUM_XP,
EPOCH_SPECTRUM_XP_CROWDING, EPOCH_SPECTRUM_RVS, EPOCH_PARAMETERS_RVS_SINGLE,
EPOCH_IMAGE, MEAN_SPECTRUM_XP, MCMC_GSP_PHOT. Its `access_url`s have exactly
the `data?ID=...&RETRIEVAL_TYPE=...&LINKING_PARAMETER=SOURCE_ID` form above.
For EPOCH_PHOTOMETRY, DataLink and the parquet file agree completely for
source 1936512041221649536 (all 137 transits, 20 columns identical).

`cdn.gea.esac.esa.int/?prefix=...` returns the browser page, not a listing;
use the cdn77-storage host for listings.
All other DR4 tables are under `Gaia/gdr4/` in the same layout (e.g.
`Variability/VariClassifierResult/`), which avoids TAP row limits.

## 2. Layout of the epoch photometry

```
data/region=<R>/sector_<SSS>/EpochPhotometry_<R>_<SSS>_<FFF>.parquet
```

* **33,470 files, 7.07 TB** (7,074,788,557,699 bytes), 211 MB on average.
* **Region `<R>`** = HEALPix address: base face in hex (`0`–`B`) + 2–6 base-4
  digits. The 1,788 regions tile the sky exactly once (no region is a prefix of
  another; their areas sum to the full sphere — checked on the file list).
  `source_id >> 35` is the level-12 NESTED pixel, so a star's region is the
  region name its 13-character address starts with
  (`simple_scripts/dr4_tools.py: hp_address, find_region`).
* **Sector `<SSS>`**: a region is split into sectors of at most 34 files
  (1,636 regions have 1 sector, 149 have 2, 3 have 3). Plain counter.
* **File `<FFF>`**: counter; files are filled to ~225 MB, the last one of a
  sector is smaller (108 MB on average). No gaps in the numbering.
* Within a sector, files are ordered and non-overlapping in `source_id`
  (checked: region 3112, sectors 001–002, 44 files). A star is never split
  between files.
* Every file has the same 23 columns, one row per transit:
  `solution_id, source_id, transit_id, g_n_obs, g_obs_time, g_flux,
  g_flux_error, g_flux_over_error, g_mag, bp_obs_time, bp_flux, bp_flux_error,
  bp_flux_over_error, bp_mag, rp_obs_time, rp_flux, rp_flux_error,
  rp_flux_over_error, rp_mag, transit_acq_flags, transit_proc_flags,
  phot_ccd_proc_flags (int[]), xp_ccd_info_flags (int[])`.
* The footer carries a VOTable header (`IVOA.VOTable-Parquet.content`) with
  units and descriptions (`g_obs_time` in d, fluxes in electron/s, ...).
  This is the IVOA **VOTable-Parquet** convention (version 1.0): a full VOTable
  (RESOURCE, 9 PARAMs such as RELEASE and CITATION, 23 FIELDs with unit, UCD,
  description) with no DATA element. astropy ≥ 7.0 (Python ≥ 3.11):
  `Table.read(f, format="parquet.votable")`; with older astropy use
  `format="parquet"` + `dr4_tools.add_units()` (units, descriptions)
  (no row filter in `parquet.votable`; for one star use `format="parquet", filters=...` and
  re-attach the header). `dr4_tools.write_votable()` fills ESA's header with
  the rows and writes a VOTable (TABLEDATA or BINARY2). The footer's time
  system is a `TIMESYS` (BARYCENTER, TCB, timeorigin 2455197.5) referenced by
  the three `*_obs_time` FIELDs. Check the DR4
  documentation for the zero point of the time columns.

### Annotation: parquet footer vs DataLink

The parquet footer and ESA's DataLink response (`RETRIEVAL_TYPE=EPOCH_PHOTOMETRY`)
give the same units, UCDs, utypes and descriptions for all 23 columns, but
only **DataLink has the three PHOTCAL groups** (PhotDM: filter identifier
`GAIA/GAIA4.G|Gbp|Grp`, zero-point flux in Jy, Vega system, wavelength).
DataLink also differs in form: source_id/solution_id as PARAMs, VOTable 1.4,
lower-case PARAM names with UCDs, `short` flags.

Policy of these tools: **nothing is invented or corrected**.
`dr4_tools.write_votable()` writes the footer VOTable as text, byte for byte,
and puts the data where the footer says "no DATA element". As a documented
last resort it inserts the PHOTCAL groups **copied verbatim** from one DataLink
response (`simple_scripts/photcal_borrowed_from_datalink_gdr4.xml`, request URL
and date inside) and adds `ID="<name>"` to the 16 FIELDs their FIELDrefs point
to, as DataLink does. Nothing else is added (inserted lines are only
re-indented to the footer's 2-space layout; base64 wrapped at 76 characters); tested by removing these three
insertions and comparing with the footer text (identical). `--no-photcal`
gives the parquet metadata only. Open: the groups come from one source's
response; that they are identical for all sources is assumed, not verified.

## 3. Granularity: row groups and pages

From the footers (`02_parquet_footer.py`), checked on 11 files of
regions 000 and 3112: a full file has **~3.75 M rows in 2 row groups**
(~2.15 M + ~1.6 M rows, ~130 + ~100 MB); the smaller last file of a sector has 1.

> [!NOTE]
> **Row-group boundaries can split a star** (row group 0 max = row group 1 min):
> e.g. source 1935008974466198016 in `EpochPhotometry_3112_002_001.parquet` has
> its first 60 transits at the end of group 0 and 137 at the start of group 1,
> 106.6 min apart. Not rare: 9 of the 10 two-group files checked (region 3112,
> sector 002, files 001-009) split a star; file 000_001_001 does not;
> `02_parquet_footer.py` names the split star. Harmless for any query that
> filters by source_id over the file (DuckDB, pyarrow/astropy `filters`: they
> prune row groups by statistics and return all matching rows). It bites code
> that treats a row group as a unit: `read_row_group(i)`, a byte range of one
> group, or Dask/Spark/multiprocessing partitions grouped by star without a
> final merge. Files do not split a star (checked on the 44 files of region 3112).
> Checked against DataLink (2026-12-18): for 1935008974466198016 the DataLink
> light curve has the same 197 transits as our selection by source_id from the
> parquet file, with identical values in all 20 data columns.


* **Row-group pruning does not help for EBs**: ~71 EBs per file on average;
  counted 17–35 EBs in every one of the 19 row groups of region 3112 sector 002.
* **For one star, remote reading is cheap — with DuckDB ≥ 2.0.** The cost
  depends strongly on the DuckDB version (bytes summed from DuckDB's HTTP log,
  `CALL enable_logging('HTTP')`, 2026-12-13; confirmed independently by a
  second agent on file 0222_001_005):

  | one star, `SELECT *` | DuckDB 2.0.1 | DuckDB 1.5.6 |
  |---|---|---|
  | 1934933417400925056 (3112_002_001, 14 % into row group 0) | **3.7 MB**, 2.5 s | 133.5 MB (= whole row group), 87 s |
  | same, `SET disable_parquet_prefetching = true` | 2.1 MB, 4.4 s | 42.0 MB, 29 s |
  | 381143133083759232 (0222_001_005, start of row group 0) | 3.9 MB, 2.9 s | 135 MB (other agent) |
  | 381403953568778624 (0222_001_005, end of row group 0) | 6.8 MB, 4.9 s | 25.2 MB for `g_mag` alone, prefetch off (other agent) |
  | one column (`g_mag`) | 0.4–0.6 MB | 7.5–8.7 MB (whole column chunk) |

  DuckDB 2.0 prunes pages with the page index; 1.5.6 does not (it reads every
  needed column chunk from its start, the whole chunk with default
  prefetching). **DuckDB 2.0 needs Python ≥ 3.11** (on 3.10 pip installs
  1.5.6): for remote one-star reads (`04_extract_light_curve.py` without
  `--file`) use Python ≥ 3.11. The bulk download reads whole files and does not
  care. Our earlier "~5 MB" (network interface) was DuckDB 2.0.1.

### Pages and the page index

Inside a row group each column is a **column chunk**, cut into **data pages**;
a page is compressed as one block, so it is the **smallest unit a reader can
fetch** (one page of one column). The files carry a **page index**
(`ColumnIndex`: min/max per page; `OffsetIndex`: byte offset, size and first
row of every page), stored next to the footer. With it a reader prunes row
groups by the footer statistics, then pages by the page index, and fetches
only the matching pages of the projected columns by HTTP range requests.

Measured in `EpochPhotometry_3112_002_001.parquet`, row group 0, with
`simple_scripts/06_page_index.py` (pyarrow does not expose page locations; the
script decodes the Thrift `OffsetIndex` itself). File 000_001_001 is the same
(~19,900 rows per page, ~1.2 MB per row slice, 112 + 77 pages):

| | |
|---|---|
| page index present | yes (`has_column_index`, `has_offset_index` for all columns) |
| pages per column chunk | 108 (one list column: 111) for 2,150,100 rows |
| rows per page | ~20,000, **page boundaries aligned across columns** |
| one row slice (20,000 rows × 23 columns) | ~1.2 MB compressed |
| sources per page | ~290 (3.75 M rows / 54,285 sources = 69 rows per source on average; median 2) |
| largest columns per row group | `transit_id` 13.5 MB, `*_obs_time` ~9 MB, fluxes/errors/mags 6–8 MB; `source_id` only 0.1 MB |

So the minimum cost of **one star is one page per projected column**, ~1.2 MB
for all 23 columns (or ~2.4 MB if it crosses a page or row-group boundary);
DuckDB 2.0.1 fetched 2.1–6.8 MB (footer, page index, merged ranges); DuckDB
1.5.6 ignores the page index (see above).

## 4. Which retrieval method? Whole files vs pages vs DataLink

Two costs: **traffic** and **time**. A page holds hundreds of sources, so a
page must be fetched if *any* of them is a target. With `t` targets per file
scattered at random over `P` row slices (~190 per full file, e.g. 108 + 80;
`simple_scripts/06_page_index.py` prints P and evaluates the formula for a file),

    share of the file to fetch  ≈  1 − exp(−t / P)

Checked against an exact computation (which pages hold which rows) on file
3112_002_001 (54,285 sources):

| targets in the file | formula | exact |
|---|---|---|
| 1 star | 0.5 % | 1.2 MB = 0.5 % |
| 5 (0.01 % of sources) | 3 % | 3 % |
| 45 EBs (0.08 % of sources, 0.24 % of rows) | 21 % | 22 % |
| 54 (0.1 %) | 25 % | 25 % |
| 162 (0.3 %) | 57 % | 58 % |
| 542 (1 %) | 94 % | 93 % |

Rule of thumb: **compare the targets per file with ~190 (the number of row
slices).** For a class of `N` stars spread over the sky, `t ≈ N / 33,470`.

| class size N | targets per file t | page-level traffic | what to use |
|---|---|---|---|
| ≲ 10⁴ | < 1 (most files have **no** target) | footer + a few MB per touched file; untouched files cost nothing | per star: `simple_scripts/04` (remote) or DataLink when it works |
| 10⁵ – 10⁶ | 3 – 30 | 1.5 – 15 % of 7.07 TB (0.1 – 1 TB) | page-level reading saves a lot of traffic; **test the time first** |
| ~2.4 × 10⁶ (EBs) | ~71 | ~31 % (~2.2 TB) | either; we downloaded whole files (simple, robust; 33,470 large requests instead of ~10⁷ small ones, but ~3× the traffic) |
| ≳ 10⁷ | ≳ 300 | ≳ 80 % | whole files (`bulk/eb_epoch_download.py`) |

Notes:
* **Column projection** cuts traffic further: e.g. only `g_obs_time`, `g_flux`,
  `g_flux_error` is ~25 MB of ~133 MB per row group; `transit_id` alone is the
  largest column.
* **Time is not traffic.** Page-level reading needs ~1 range request per
  target per column (a few × 10⁷ requests for the EBs, ~70 KB each); at
  ~85 MB/s that is ~1,000 requests per second in flight. Whether the CDN
  allows that has **not** been tested; whole-file downloads are bandwidth-bound
  and predictable.
* **Overhead per request** is small: HTTP request + response headers
  ~0.5–1 KB (typical values, not measured here); a TCP + TLS handshake ~5 KB,
  but only for a new connection (readers reuse connections). With ~70 KB pages
  that is ~1.5 %: for the EBs ~5 × 10⁷ requests ≈ 50 GB on ~2.2 TB, plus
  footer + page index per file (~80 KB × 33,470 ≈ 2.7 GB). TCP/IP packet
  headers (~3 %) apply to whole-file downloads too. The larger unknown is
  **over-fetching**: readers merge nearby ranges or read ahead. For one star
  DuckDB 2.0.1 fetched 3.7–6.8 MB where the page minimum is ~1.2 MB (3–6×),
  and DuckDB 1.5.6 a whole row group; so measure the traffic of the actual
  reader before trusting the page-level estimates above.
  Each request also costs the server work and a log line, which does not show
  up as traffic.
* Assumptions: targets spread at random in file order; page sizes measured in
  one file (region 3112) — check another file before relying on it.
* EB light curves are ~70–80 rows on average (section 6), not much longer
  than the average source (69 rows in file 3112_002_001); the row share of a
  class barely matters, the **number of stars per file** does.

## 5. Bulk extraction
: `bulk/eb_epoch_download.py`

Decision (see `docs/eb_epoch_photometry_findings_for_agent.md`): download every
whole file, filter locally against the target ids, delete the raw file.

Per file: `curl --continue-at -` to `OUT/tmp/<name>.part` → size check against
the listing → DuckDB `COPY (SELECT f.* FROM read_parquet(part) f SEMI JOIN ids
...) TO OUT/eb/<region>/<sector>/<name>_eb.parquet (zstd)` → delete raw →
append to `OUT/done.tsv` (fsync). The `COPY` passes the source file's
`IVOA.VOTable-Parquet.*` key/value metadata unchanged (`KV_METADATA`), so every
output is VOTable-Parquet like ESA's files (needs DuckDB >= 1.1).

| Situation | Behaviour |
|---|---|
| network error (curl 5,6,7,16,18,28,35,52,55,56,92), stall (<5 KB/s for 120 s) | resume the same `.part` after 10 s … 10 min, forever |
| HTTP error, wrong size, unreadable parquet | retry `--max-attempts` (6) times, then `OUT/failed.tsv`; next run retries |
| Ctrl+C / SIGTERM | stops curls, keeps `.part`, exits in ~2 s; second Ctrl+C exits at once |
| free disk < `--min-free-gb` (20) | waits |
| different id list in same `--out` | refuses (`ids_fingerprint.txt`), `--force` overrides |

Outputs written by versions before commit `4022644` lack the header:
`bulk/add_votable_header.py --out OUT` adds it afterwards (local, takes the
header from one ESA file's 16 KB footer; rewrites each file atomically with a
row-count check; skips files that have it; safe to rerun). The header of a
region-000 file and a region-3112 file are byte-identical.

`bulk/run_until_done.sh` (same arguments) runs the script in batches of
`FILES_PER_RUN` (1000) files with `--max-files`, each batch a fresh process, and
restarts after `RESTART_DELAY` (30 s) when a run ends or is killed (exit 137 =
SIGKILL, e.g. out-of-memory killer). Stops when done.tsv covers files.tsv,
after 3 runs without progress, or on Ctrl+C. Tested: normal run, SIGKILL
mid-run (complete result, no duplicates), Ctrl+C (clean stop, no restart).
**Memory and DuckDB 1.5.x.** With DuckDB 1.5.6 an earlier version of the script
grew by ~20 MB per file (to ~30 GB, then "Killed" by the kernel's out-of-memory
killer; speed dropped as the machine began to swap). Cause, found with a minimal
loop: DuckDB's *external file cache*, which in 1.5.6 keeps data of every file
path read on a long-lived connection. A new connection per file, re-reading the
same path, or `SET enable_external_file_cache = false` keep memory flat; DuckDB
2.0.1 does not grow either way. The script now switches the cache off (each file
is read once, so the cache saves no time). Tested: 1.5.6 flat at ~130 MB over
200 files with the setting, 4 GB without it. `--memory-limit` alone only slowed
the growth (+2.2 MB per file with 1 GB).

Files in `OUT/`: `files.tsv` (file list, made once), `done.tsv`, `failed.tsv`,
`log.txt`, `ids_fingerprint.txt`, `tmp/`, `eb/`.

Options: `--workers` (4), `--limit-rate` (per curl), `--min-free-gb`,
`--max-attempts`, `--file-list` (use a local `_data_file_sizes.txt`),
`--regions a,b`, `--max-files N`, `--duckdb-threads`, `--memory-limit`,
`--status [--count-sources]`.

Tested offline against a local copy of 11 files (header byte-identical in
all outputs, data identical to the run without it), including a test server that
drops 40 % of connections and a Ctrl+C mid-run: result identical to a clean run
(72,357 rows, 482 sources, matching the earlier independent extraction).

### Measured numbers

| | |
|---|---|
| fast host, 4 workers | 73–85 MB/s total, ~23 h of downloading for 7.07 TB |
| slow host | 1.74 MB/s, would be ~47 days |
| output, region 3112 sector 002 | 5.1 MB for 10 files, 482 EBs |
| **full run** (2026-12-11 → 2026-12-13, incl. restarts after out-of-memory kills, see above) | 33,470 / 33,470 files, 0 failed |
| **output total** | **14 GB**, 203,728,719 rows, **2,392,500 sources = all EB ids** |

## 6. EB light-curve lengths

Transits per EB (rows of epoch photometry per source in the bulk output),
complete run, 2026-12-13:

| | |
|---|---|
| EBs with epoch photometry | **2,392,500 = all ids** of `vari_eclipsing_binary` |
| transits (rows) in total | 203,728,719 |
| transits per EB: median | 81 |
| mean | 85.2 |
| min / max | 21 / 303 |

(At half of the files, 1,270,874 EBs: median 73, mean 79.3, max 299 — the
numbers depend on which part of the sky is included.)

* Region-dependent (Gaia scanning law): the 45 EBs in
  `EpochPhotometry_3112_002_001.parquet` (AA And field) have ~198 transits on
  average — 2.5× typical. Do not generalise from one file.
* Minimum 21: no EB with fewer transits; plausibly a minimum number of epochs
  for the classification (not checked against the DR4 documentation).
* All sources (one file, 3112_002_001): mean 69, median 2 transits per source.
* Query used:
  ```python
  duckdb.sql("""SELECT count(*) n_eb, sum(n), median(n), avg(n), min(n), max(n) FROM
      (SELECT source_id, count(*) n FROM read_parquet('OUT/eb/**/*.parquet') GROUP BY source_id)""")
  ```

## 7. Merging / reading the output

```python
import duckdb
rel = duckdb.sql("SELECT * FROM read_parquet('OUT/eb/**/*.parquet', hive_partitioning=false)")
rel.filter("source_id = 1934933417400925056").show()
```
To produce one file: `COPY (SELECT * FROM read_parquet(...) ORDER BY source_id, transit_id) TO 'all_eb.parquet' (COMPRESSION zstd)`.

### One VOTable per star: `bulk/eb_parquet_to_votables.py`

`--in OUT --out VODIR` writes `VODIR/region=R/sector_S/lc_<source_id>.vot`
for every star, BINARY2 by default (`--tabledata` for XML rows), with
`dr4_tools.write_votable()`, i.e. exactly what `04_extract_light_curve.py`
makes, plus two documented options of that function:

* `as_params`: `source_id` (and `solution_id` when constant within the star,
  which it was in all tested files) turn from FIELDs into PARAMs, as in
  DataLink responses. The FIELD element is rewritten in place: ESA's name,
  datatype, UCD and DESCRIPTION, plus `value="..."`. `--keep-columns` disables it.
* `title`: `<DESCRIPTION>Gaia DR4 <source_id> epoch photometry</DESCRIPTION>`
  as the first child of `<VOTABLE>`.
* `table_name`: `<TABLE name="Epoch photometry for Gaia DR4 <source_id>">`
  instead of ESA's `name="epoch_photometry"` (tools such as TOPCAT show it as
  the table's name); the TABLE's DESCRIPTION stays ESA's.

So each file differs from ESA's parquet header only by: these three, the 16 FIELD
IDs and the 3 PHOTCAL groups borrowed from DataLink, and the DATA. Resumable
(`VODIR/_done.txt` per parquet file, `.vot.tmp` + rename per star), parallel
(`--workers`, default all CPUs), `--status`.

Afterwards, `bash bulk/flatten_votables.sh VODIR` (`--dry-run` first if you
like) moves `region=R/sector_S/lc_<id>.vot` to `region_R/lc_<id>.vot`: the
region is the HEALPix pixel and stays; sectors only chunk a region into files
(≤ 34) and carry no spatial information. 1,788 region folders, median ~1,100
and at most ~5,700 stars each (from the file counts per region × ~72 EBs per
file). `mv -n`, never overwrites (a clash is reported and its folder kept);
refuses to run while the conversion runs or `*.vot.tmp` files exist; rerunnable.
Tested on 2,991 VOTables: all moved, checksums unchanged, rerun = no-op, a
planted name clash left both files intact.

Tested (2026-12-13, Python 3.10/astropy 6.1.7 and 3.11/astropy 8.0.3,
byte-identical outputs): 2,991 stars from 11 files — title, PARAM values, 21
FIELDs, 3 PHOTCAL groups, data equal to the parquet rows (NaN-aware, list
columns too), and the header text equal to ESA's footer after undoing exactly
the documented changes; Ctrl+C mid-run + rerun = clean run. Cost: ~33 ms per
star per core; ~66 KB per star at ~200 transits (~11 KB header + PHOTCAL,
~0.28 KB per transit): ~85 GB for the 2,392,500 EBs.

## 8. Things that did not work (so you need not try)

* **DataLink** (`gea.esac.esa.int/data-server/data`, astroquery
  `Gaia.load_data`): ~30 s per star, frequent HTTP 500 / connection resets in
  Dec 2026; `DATA_STRUCTURE='INDIVIDUAL'` is deprecated → `DATAMODEL_STANDARD`.
* **TAP** for the EB list: row limits; the CDN parquet copy of the table is simpler.
* **Many DuckDB/httpfs connections in parallel** for bulk work: timeouts and
  "Too many open files" (see `docs/`).
