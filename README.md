# Gaia DR4 epoch photometry tools

Small, readable scripts for working with the **Gaia DR4 epoch photometry**
(per-transit G/BP/RP light curves) that ESA publishes as 33,470 parquet files
(~7 TB) — from "which file holds my star?" to "light curves of all 2.39 million
eclipsing binaries".

**New here? Start with [HOWTO_for_dummies.md](HOWTO_for_dummies.md).**

> [!NOTE]
> **A light curve can be split between the two row groups of a parquet file.**
> If you select stars by `source_id` (DuckDB, astropy or pyarrow with
> `filters`, all scripts here), you get the whole light curve and **need not
> worry**. It matters only for code that processes row groups one by one
> (e.g. `read_row_group(0)`): in 9 of the 10 two-group files we checked, the
> star at the boundary has part of its transits in each group (example: source
> 1935008974466198016, 60 + 137 transits). Files do not split stars (checked on
> the 44 files of region 3112).

## What is inside

```
HOWTO_for_dummies.md        step-by-step guide, no prior knowledge needed  <- start here
HOWTO.md                    technical notes: data layout, measurements, how the bulk script works
requirements.txt            astropy, pyarrow, duckdb, pandas

simple_scripts/             one small script per question, run them in order
  01_region_for_source_id.py               source_id -> HEALPix -> region folder
  02_parquet_footer.py                     look inside a parquet file (columns, row groups) via its 16 KB footer
  03_find_file_for_source_id.py            the exact file + row group of a star
  04_extract_light_curve.py                one star's light curve -> VOTable with ESA's full header
  05_split_by_filter.py                    that VOTable -> one VOTable per filter (G, BP, RP), by ESA's PHOTCAL groups
  06_page_index.py                         pages inside a file: how much a selective reader must download
  07_epoch_images_to_fits.py               DataLink EPOCH_IMAGE (raw CCD windows) -> FITS: one cube per CCD for ds9 (--cube), or one image per window
  08_epoch_images_overview.py              the same windows as one PNG: a row per transit, a column per CCD (needs matplotlib)
  dr4_tools.py                             the shared functions, each short and commented
  photcal_borrowed_from_datalink_gdr4.xml  ESA's PHOTCAL groups, copied verbatim from DataLink (provenance inside)

bulk/                       the big job
  get_eb_ids.sh             download the DR4 eclipsing-binary table (0.4 GB) -> eb_ids.parquet
  eb_epoch_download.py      all files -> keep EB rows -> delete raw; resumable, survives network drops;
                            outputs keep ESA's VOTable header (VOTable-Parquet)
  add_votable_header.py     puts that header into outputs of older versions (before 4022644)
  run_until_done.sh         runs eb_epoch_download.py in batches, restarts it if it is killed
  eb_parquet_to_votables.py the output -> one VOTable per star (all filters, PHOTCAL, like DataLink)
  flatten_votables.sh       region=R/sector_S/ -> region_R/ for those VOTables

docs/                       background and the reasoning behind the bulk method
  gaia_dr4_epoch_photometry_healpix.md        from source_id to region, explained
  gaia_dr4_eb_epoch_photometry_bulk_download.md  what was tested and why whole-file download
  eb_epoch_photometry_findings_for_agent.md   short summary of that decision
```

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd simple_scripts
python 04_extract_light_curve.py 1934933417400925056   # -> lc_1934933417400925056.vot
```

## Requirements

Linux or macOS, Python ≥ 3.10, `curl`; `wget` and `md5sum` for `get_eb_ids.sh`.
All scripts tested with Python 3.10 (astropy 6.1.7, DuckDB 1.5.6) and 3.11
(astropy 8.0.3, DuckDB 2.0.1), with identical results. Only astropy's one-line
reader `Table.read(f, format="parquet.votable")` needs **astropy ≥ 7.0, i.e.
Python ≥ 3.11**; our scripts do not use it.
**VOTable first**: ESA's DR4 parquet files carry a full VOTable header
(IVOA VOTable-Parquet), and every output of these tools keeps it.
astropy is used for tables and output files; pyarrow reads parquet footers;
DuckDB is used where it is much simpler (remote reads, filtering millions of rows).

## Data credit

Data: ESA Gaia mission, Gaia Data Release 4, from the Gaia archive CDN
(`https://cdn.gea.esac.esa.int/Gaia/gdr4/`). See `_citation.txt` and
`_license.txt` there for how to cite and use the data.

## License

The code and documentation in this repository are released under the MIT License
(see [LICENSE](LICENSE)). The Gaia data themselves are not part of this
repository and are subject to ESA's terms.
