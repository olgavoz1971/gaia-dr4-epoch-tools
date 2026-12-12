# Findings: bulk EB epoch photometry extraction — decision and rationale

Context for the agent: this summarises what the spike scripts and manual tests established, and the resulting implementation decision. You've already seen the scripts and sample parquet files; this is the "why", not a repeat of the "how".

## Target set

~2,392,500 eclipsing binaries, selected via `gaiadr4.vari_classifier_result` (`classifier_name='Ovr'`, `classifier_best_class_name='ECL'`) — used in place of `gaiadr4.vari_eclipsing_binary` (2,392,500 objects too, but not yet indexed at ESAC).

## Why not targeted remote filtering (httpfs range reads, column projection)

We tested both targeted extraction (DuckDB + `httpfs`, filtering by `source_id`, projecting a subset of columns) and brute-force whole-file download + local filter. Targeted extraction looked faster in initial tests, but the byte-budget analysis showed the speedup was explained almost entirely by **column projection** (fetching ~10/23 columns), not by row-group pruning. We need all 23 columns for this task, so that saving isn't available.

We then checked directly whether row-group pruning could help on its own:

```sql
SELECT row_group_id, row_group_num_rows, total_compressed_size
FROM parquet_metadata('<file_url>')
WHERE path_in_schema = 'source_id';
```

Result: **each file has only 2 row-groups**, split roughly 57%/43% by row count (one measured example: 2,157,451 / 1,592,592 rows, out of ~3.75M rows/file).

Density check: average EBs per file = 2,392,500 EBs / 33,470 total files ≈ **71.5 EBs/file** (this ratio holds regardless of total catalogue size — it's just EB count ÷ file count). Split across 2 row-groups: roughly ~41 and ~30 EBs per group on a typical file. The probability either row-group has zero matching EBs is negligible.

**Conclusion: row-group pruning cannot help — every file, and both row-groups within every file, will contain EB matches almost always.** Combined with needing all columns, there is no mechanism left that reduces bytes transferred below a full-file read. Targeted remote filtering therefore transfers essentially the same data as whole-file download while being more fragile (hit `httpfs` request timeouts and file-descriptor exhaustion under concurrency in testing — not query bugs, just this mechanism not being suited to the access pattern).

## Decision: whole-file download, local filter, delete

Implement as: parallel whole-file download (moderate concurrency — see below) → local filter against the target `source_id` list → append matches to output → delete the raw file before proceeding. This is necessary because effectively **all ~33,470 files will need to be read in full** — there's no available partition (column or row-group) fine enough to avoid it for this query.

Implementation requirements:

- **Do not inline the id list into SQL.** At ~2M ids, a `WHERE source_id IN (...)` literal list is not viable. Load the target ids into a table once (from the classifier-result query output) and filter each downloaded file via a join:
  ```sql
  SELECT f.* FROM read_parquet('<local_file>') f
  JOIN target_ids t ON f.source_id = t.source_id
  ```
- **Delete each raw file immediately after filtering it**, before moving to the next. Peak disk use should be bounded by (concurrency level) × (one file size, ~225 MB), not by the ~7.5 TB dataset total.
- **Enumerate all sectors within each region**, not just the first found — a region can have more than one sector subfolder (encountered during testing: `region=3112` had `sector_001` and `sector_002`; checking only the first gave a false "not found" for a known star).
- **Concurrency**: 5-way parallel download was a reasonable point on the test connections used (higher concurrency hit request timeouts and file-descriptor limits without clearly improving throughput — the bottleneck is aggregate bandwidth, which doesn't scale with more connections past a point). Recalibrate this on the actual deployment host rather than assuming the same number holds — bandwidth measured varied by ~41× between the two machines tested.
- **Retry/backoff** on transient download failures, and a **resume manifest** (track completed files) so an interrupted run doesn't restart from scratch or silently redo work.
- Raise the process file-descriptor limit (`ulimit -n`) regardless of the concurrency level chosen, as a precaution.

## Still open (not resolved by the spikes)

- No full enumeration yet of which regions/sectors the real target set falls into — only two sectors were used for testing. The real run needs to walk the full directory tree.
- No full-dataset timing has been measured; all estimates (~18 hours at ~2s/file on a fast connection) are extrapolated from two sectors on one host and should be treated as rough.
