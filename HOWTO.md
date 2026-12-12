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
  description) with no DATA element. astropy: `Table.read(f, format="parquet.votable")`
  (no row filter there; for one star use `format="parquet", filters=...` and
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

> [!WARNING]
> **Row-group boundaries can split a star** (row group 0 max = row group 1 min):
> e.g. source 1935008974466198016 in `EpochPhotometry_3112_002_001.parquet` has
> its first 60 transits at the end of group 0 and 137 at the start of group 1,
> 106.6 min apart. Not rare: 9 of the 10 two-group files checked (region 3112,
> sector 002, files 001-009) split a star; file 000_001_001 does not.
> `02_parquet_footer.py` names the split star. Select by source_id over the whole file; code that processes
> one row group at a time gets incomplete light curves. Files do not split a
> star (checked on the 44 files of region 3112).


* **Row-group pruning does not help for EBs**: ~71 EBs per file on average;
  counted 17–35 EBs in every one of the 19 row groups of region 3112 sector 002.
* **For one star, remote reading is cheap**: DuckDB (`httpfs`) extracting one
  star from a remote file received **~5 MB** of a 233 MB file (measured on the
  network interface), i.e. it skips pages, not only row groups.
  Whether this also pays off for ~70 scattered EBs per file (the bulk case)
  has **not** been measured; see the findings in `docs/`.

## 4. Bulk extraction: `bulk/eb_epoch_download.py`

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
| fast host, 4 workers | 82–85 MB/s total, ~23 h for 7.07 TB |
| slow host | 1.74 MB/s, would be ~47 days |
| output, region 3112 sector 002 | 5.1 MB for 10 files, 482 EBs |
| expected output total | ~20–40 GB |

## 5. Merging / reading the output

```python
import duckdb
rel = duckdb.sql("SELECT * FROM read_parquet('OUT/eb/**/*.parquet', hive_partitioning=false)")
rel.filter("source_id = 1934933417400925056").show()
```
To produce one file: `COPY (SELECT * FROM read_parquet(...) ORDER BY source_id, transit_id) TO 'all_eb.parquet' (COMPRESSION zstd)`.

## 6. Things that did not work (so you need not try)

* **DataLink** (`gea.esac.esa.int/data-server/data`, astroquery
  `Gaia.load_data`): ~30 s per star, frequent HTTP 500 / connection resets in
  Dec 2026; `DATA_STRUCTURE='INDIVIDUAL'` is deprecated → `DATAMODEL_STANDARD`.
* **TAP** for the EB list: row limits; the CDN parquet copy of the table is simpler.
* **Many DuckDB/httpfs connections in parallel** for bulk work: timeouts and
  "Too many open files" (see `docs/`).
