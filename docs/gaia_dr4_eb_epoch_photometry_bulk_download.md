# Gaia DR4 Eclipsing-Binary Epoch Photometry — Bulk Download Strategy

**Purpose:** specification/handoff for implementing the bulk extraction pipeline. This document records what was tested, what was ruled out, and the recommended approach — not production code.

## 1. Objective

Retrieve epoch photometry (`EpochPhotometry`: FoV-transit G/BP/RP) for ~2,000,000 eclipsing binaries identified from:

```sql
SELECT source_id
FROM gaiadr4.vari_classifier_result
WHERE classifier_name = 'Ovr'
  AND classifier_best_class_name = 'ECL'
```

(`classifier_name='Ovr'` = production one-vs-rest classifier; `'OvrCv'` is cross-validation only, not used.)

## 2. Why not DataLink

Per-source DataLink EPOCH_PHOTOMETRY retrieval measured at ~30s/star. At 2M sources this is infeasible (~2 years serial). Bulk Parquet access is the only viable route.

## 3. Data source and repository layout

Base: `https://cdn.gea.esac.esa.int/Gaia/gdr4/Photometry/EpochPhotometry/`

- Listing/metadata backend (S3-compatible, used for programmatic directory listing): `https://gaia-dr4.eu-1.cdn77-storage.com/`
  - Query form: `?prefix=<path>&delimiter=/` → XML `ListBucketResult` with `<CommonPrefixes>` (subfolders) and `<Contents><Key>` (files).
  - The XML namespace `http://s3.amazonaws.com/doc/2006-03-01/` is a reused schema identifier only — no request is ever made to Amazon.
  - `cdn.gea.esac.esa.int/?prefix=...` does **not** return real listings — it serves the static browser page/JS shell. Use the `cdn77-storage.com` backend for listings; use `cdn.gea.esac.esa.int` for the actual file bytes.

- File path pattern: `data/region=<N>/sector_<NNN>/EpochPhotometry_<region>_<sector>_<file>.parquet`
  - Region folder names are irregular-length (`000`, `0010`, `223`, `3112`, `32032`, ...) — consistent with adaptive HEALPix/HATS partitioning (colleague-confirmed; see `healpix29` field in `gaia_source`).
  - Lexicographic sort of region names tracks ascending `source_id` (confirmed empirically).
  - **A region can contain more than one sector subfolder** (e.g. `region=3112` has `sector_001` and `sector_002`). Any enumeration logic must check all sectors within a region, not just the first found — missing this caused an initial false "not found" for a known star (AA And).
  - Within one sector, files are sequentially ordered and non-overlapping in `source_id` (confirmed across `region=3112/sector_002/`, files 001–010).
  - Dataset size: 33,470 files total, ~225 MB each, ~7.5 TB overall (per `_data_file_sizes.txt` manifest).

- `source_id` → HEALPix(level 12) = `source_id >> 35`, consistent with the sky-position partitioning.

## 4. Schema (confirmed via `DESCRIBE SELECT * FROM read_parquet(...)`)

23 columns:
`solution_id` (BIGINT), `source_id` (BIGINT), `transit_id` (BIGINT), `g_n_obs` (INTEGER), `g_obs_time` (DOUBLE), `g_flux` (FLOAT), `g_flux_error` (FLOAT), `g_flux_over_error` (FLOAT), `g_mag` (FLOAT), `bp_obs_time` (DOUBLE), `bp_flux` (FLOAT), `bp_flux_error` (FLOAT), `bp_flux_over_error` (FLOAT), `bp_mag` (FLOAT), `rp_obs_time` (DOUBLE), `rp_flux` (FLOAT), `rp_flux_error` (FLOAT), `rp_flux_over_error` (FLOAT), `rp_mag` (FLOAT), `transit_acq_flags` (INTEGER), `transit_proc_flags` (INTEGER), `phot_ccd_proc_flags` (INTEGER[]), `xp_ccd_info_flags` (INTEGER[]).

All 23 columns are required for this task (no column projection possible).

## 5. Approaches evaluated

### 5.1 Targeted remote filtering (DuckDB + httpfs)

Per-file: bracket candidate files by footer min/max of `source_id` (cheap metadata-only read), then run a batched query per file:

```sql
SELECT * FROM read_parquet('<url>') WHERE source_id IN (...)
```

run across files with a thread pool (one DuckDB connection per worker).

**Result on a slow (local) connection:** sequential 330.81s → 5-way parallel 191.35s (1.73× — well below naive 5× scaling) for 482 ids / 1 sector (10 files), using 10 projected columns.

**Result on a fast (remote) connection, same case:** 25.91s parallel (confounded by cache warm-up from repeated testing on the same files — see §6).

**Clean (uncached) remote result**, fresh sector (`region=3112/sector_001`, 34 files, 1,494 ids, 5-way parallel): **42.13s** ≈ 1.24s/file. This is the only trustworthy targeted-filtering number.

### 5.2 Brute-force whole-file download

Plain `curl`, whole files, then filter locally.

- Local (slow connection), sequential, 10 files, all columns: **1268.6s** (real), user=11.4s/sys=19.1s → network-bound, not CPU-bound.
- Remote (fast connection), single file: **4.64s** (48.5 MB/s).
- Remote, 2 files concurrently: **10.55s** combined (≈41.9 MB/s aggregate) — confirms the remote link has an aggregate bandwidth ceiling (~48 MB/s), not a per-connection cap: concurrency does not multiply throughput, it divides a fixed pipe.
- Remote, all 34 files of a fresh sector, parallel curl: **65.7s** (≈1.93s/file, ≈114 MB/s — faster than the 2-file test suggested, likely helped by more concurrent connections and/or residual caching from prior tests on the same files).

## 6. Why the targeted approach looked faster, and why that doesn't hold once all columns are needed

A byte-budget analysis (10 selected columns ≈ 34% of total row bytes vs 66% for the 13 skipped columns, two of which are `INTEGER[]` arrays) showed the ~3.8× speedup of targeted-vs-brute-force tracked almost exactly with the fraction of **columns** read, not with how many rows were skipped. That is: **column projection**, not row-group pruning, explained essentially all of the saving.

This was confirmed directly by inspecting row-group metadata:

```sql
SELECT row_group_id, row_group_num_rows, total_compressed_size
FROM parquet_metadata('<url>')
WHERE path_in_schema = 'source_id';
```

Result: **each file has only 2 row-groups**, each spanning roughly half the file's ~3.75M rows. Because target ids are scattered fairly evenly within a sector, almost any file's subset of target ids falls across both halves — so a row-filtered query still has to read both row-groups, i.e. essentially the whole file. **Row-group pruning provides no practical benefit here.**

**Consequence:** since this task needs all 23 columns, the only mechanism that ever gave a real transfer saving (column projection) is unavailable, and the other candidate mechanism (row-group pruning) is structurally ineffective given the file layout (only 2 coarse row-groups/file). Targeted remote filtering therefore transfers essentially the same total bytes as whole-file download, while being more fragile:

- `httpfs` requests to `cdn.gea.esac.esa.int` hit `_duckdb.Error: Timeout was reached` at higher concurrency (10 workers) on the remote host — consistent with the same bandwidth ceiling, not a bug.
- 10 parallel DuckDB connections (each with its own httpfs connection pool) exhausted the process file-descriptor limit (`Too many open files`, default `ulimit -n 1024`) before the timeout issue was even reached.

## 7. Recommended method

**Whole-file parallel download with immediate local filter-and-delete.** No remote range-based filtering, no column projection (not usable), no row-group pruning (not effective).

Per file, in a worker pool (≈5 concurrent — higher concurrency on this link showed diminishing/negative returns; confirm per deployment host):

1. Download the file (plain `curl`/HTTP GET) to a local temp path.
2. Filter locally (DuckDB or pandas) against the target `source_id` list.
   - **Do not inline 2,000,000 ids into a SQL `IN (...)` literal list.** Load the id list once into a table (from the VOTable/CSV of classifier results) and filter via a join:
     ```sql
     SELECT f.*
     FROM read_parquet('<local_file>') f
     JOIN target_ids t ON f.source_id = t.source_id
     ```
3. Append matched rows to the running output.
4. **Delete the raw downloaded file immediately** — do not accumulate the full dataset on disk. This bounds peak disk use to roughly (number of concurrent workers) × (one file size), not the ~7.5 TB dataset total.
5. Proceed to the next file.

### Expected scale

- Per-file rate observed on a fast connection: ~1.9–2.0s/file (whole-file download) to ~1.2s/file (targeted, not recommended per §6).
- Full dataset (33,470 files) at ~2s/file ≈ **~18 hours** on a well-connected host. Actual runtime depends heavily on the deployment machine's bandwidth — **run the single-file (`curl -o /dev/null`) and 2-concurrent-file timing tests from §5.2 on the actual deployment host first** to calibrate before committing to a full run; the difference between a slow and fast connection measured here was ~41×.
- Expected output volume: ~2M sources × ~100–150 epoch rows/source (per the 482-id test: 72,357 rows / 482 sources ≈ 150 rows/source) ≈ 200–300M rows total, all 23 columns — tens of GB, not terabytes.

### Robustness requirements for the real run (not yet built/tested at full scale)

- Retry-with-backoff on transient download failures (connection resets observed even on a good connection during testing).
- Resume capability: skip files already downloaded+filtered+deleted (track via a manifest/log, not by re-checking remote state).
- Raise `ulimit -n` on the deployment host regardless of method, as a precaution.
- Enumerate **all** sectors within each region (not just the first found) when walking the directory tree — see §3.

## 8. Open items not yet resolved

- Full enumeration of which regions/sectors actually contain EB source_ids has not been generated yet (only two example sectors tested: `region=3112/sector_001` and `sector_002`). This enumeration is a prerequisite for the real run and is not covered by this document.
- The ~18-hour estimate is extrapolated from two sectors on one remote host; not validated at full dataset scale.
