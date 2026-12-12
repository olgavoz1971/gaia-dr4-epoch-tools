#!/usr/bin/env bash
# Download the Gaia DR4 eclipsing-binary table (vari_eclipsing_binary) from the
# ESA CDN as parquet files, verify the checksums, and write eb_ids.parquet
# (one column: source_id, 2,392,500 rows) for eb_epoch_download.py.
#
# No TAP query, so no row limits: 1,788 files, 0.40 GB.
# Safe to rerun: wget -c continues interrupted downloads.
#
# Usage:  bash get_eb_ids.sh [folder]      (default folder: ./VariEclipsingBinary)
set -euo pipefail

DIR=${1:-VariEclipsingBinary}
B=https://cdn.gea.esac.esa.int/Gaia/gdr4/Variability/VariEclipsingBinary/

mkdir -p "$DIR"
cd "$DIR"
curl -sS --fail -O "${B}_data_file_sizes.txt" -O "${B}_MD5SUM.txt"
cut -f1 _data_file_sizes.txt | sed "s#^\./#$B#" > urls.txt
echo "downloading $(wc -l < urls.txt) files ..."
wget -q -c -x -nH --cut-dirs=4 --tries=0 --waitretry=30 -i urls.txt
md5sum -c --quiet _MD5SUM.txt && echo "checksums OK"

python3 - <<'EOF'
import duckdb
duckdb.sql("""COPY (SELECT DISTINCT source_id FROM read_parquet('data/**/*.parquet', hive_partitioning=false)
              ORDER BY 1) TO 'eb_ids.parquet'""")
n = duckdb.sql("SELECT count(*) FROM 'eb_ids.parquet'").fetchall()[0][0]
print(f"eb_ids.parquet: {n:,} source_ids")
EOF
echo "done: $(pwd)/eb_ids.parquet"
