# Gaia DR4 epoch photometry tools

Small, readable scripts for working with the **Gaia DR4 epoch photometry**
(per-transit G/BP/RP light curves) that ESA publishes as 33,470 parquet files
(~7 TB) — from "which file holds my star?" to "light curves of all 2.39 million
eclipsing binaries".

**New here? Start with [HOWTO_for_dummies.md](HOWTO_for_dummies.md).**

## What is inside

```
HOWTO_for_dummies.md        step-by-step guide, no prior knowledge needed  <- start here
HOWTO.md                    technical notes: data layout, measurements, how the bulk script works
requirements.txt            astropy, pyarrow, duckdb, pandas

for_dummies/                one small script per question, run them in order
  01_region_for_source_id_for_dummies.py   source_id -> HEALPix -> region folder
  02_parquet_footer_for_dummies.py         look inside a parquet file (columns, row groups) via its 16 KB footer
  03_find_file_for_source_id_for_dummies.py  the exact file + row group of a star
  04_extract_light_curve_for_dummies.py    one star's light curve -> VOTable with ESA's full header
  05_split_by_filter_for_dummies.py        that VOTable -> one VOTable per filter (G, BP, RP), by ESA's PHOTCAL groups
  dr4_tools.py                             the shared functions, each short and commented
  photcal_borrowed_from_datalink_gdr4.xml  ESA's PHOTCAL groups, copied verbatim from DataLink (provenance inside)

bulk/                       the big job
  get_eb_ids.sh             download the DR4 eclipsing-binary table (0.4 GB) -> eb_ids.parquet
  eb_epoch_download.py      all files -> keep EB rows -> delete raw; resumable, survives network drops;
                            outputs keep ESA's VOTable header (VOTable-Parquet)
  add_votable_header.py     puts that header into outputs of older versions (before 4022644)

docs/                       background and the reasoning behind the bulk method
  gaia_dr4_epoch_photometry_healpix.md        from source_id to region, explained
  gaia_dr4_eb_epoch_photometry_bulk_download.md  what was tested and why whole-file download
  eb_epoch_photometry_findings_for_agent.md   short summary of that decision
```

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd for_dummies
python 04_extract_light_curve_for_dummies.py 1934933417400925056   # -> lc_1934933417400925056.vot
```

## Requirements

Linux or macOS, Python ≥ 3.9, `curl`; `wget` and `md5sum` for `get_eb_ids.sh`.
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
