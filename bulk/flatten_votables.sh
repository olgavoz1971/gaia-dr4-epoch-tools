#!/usr/bin/env bash
# Flatten the folders of eb_parquet_to_votables.py:
#
#     VODIR/region=3112/sector_002/lc_<source_id>.vot   ->   VODIR/region_3112/lc_<source_id>.vot
#
#   bash flatten_votables.sh VODIR            # do it
#   bash flatten_votables.sh VODIR --dry-run  # only say what would happen
#
# * Region folders are kept (a region is a HEALPix pixel: it says where on the
#   sky the stars are); "region=R" becomes "region_R". The "region=" form is
#   Hive naming, useful for parquet tools, meaningless for VOTables.
# * Sector folders are dropped: they only split a region into files of at most
#   34 parquet files, with no spatial meaning.
# * File names are unique (one source_id each), so nothing can collide. The
#   script never overwrites: an existing file with the same name is left in
#   its sector folder and reported, and that folder is then not removed.
# * Run it AFTER eb_parquet_to_votables.py has finished (not while it writes).
#   Can be rerun: already flattened folders are simply not there any more.
set -u

VODIR=${1:?usage: bash flatten_votables.sh VODIR [--dry-run]}
DRY=${2:-}
[ -d "$VODIR" ] || { echo "no folder $VODIR"; exit 2; }
if pgrep -f eb_parquet_to_votables.py > /dev/null; then
    echo "eb_parquet_to_votables.py is still running: wait until it has finished"; exit 1
fi
if [ -n "$(find "$VODIR" -name '*.vot.tmp' -print -quit)" ]; then
    echo "unfinished *.vot.tmp files in $VODIR: rerun eb_parquet_to_votables.py first"; exit 1
fi

moved=0 regions=0 problems=0
for rdir in "$VODIR"/region=*/; do
    [ -d "$rdir" ] || continue                         # no region=* folders (left)
    rdir=${rdir%/}
    r=${rdir##*/region=}
    dest="$VODIR/region_$r"
    n=$(find "$rdir" -mindepth 2 -maxdepth 2 -name '*.vot' | wc -l)
    regions=$((regions + 1))
    if [ "$DRY" = "--dry-run" ]; then
        echo "region=$r: $n VOTables -> region_$r/"
        moved=$((moved + n))
        continue
    fi
    mkdir -p "$dest"
    for sdir in "$rdir"/sector_*/; do
        [ -d "$sdir" ] || continue
        # mv -n: never overwrite; '+' passes many files per mv call (fast)
        find "$sdir" -maxdepth 1 -name '*.vot' -exec mv -n -t "$dest" {} +
        if rmdir "$sdir" 2> /dev/null; then :; else
            echo "kept $sdir: $(ls -A "$sdir" | wc -l) file(s) could not be moved (same name in $dest?)"
            problems=$((problems + 1))
        fi
    done
    rmdir "$rdir" 2> /dev/null || { echo "kept $rdir (not empty)"; problems=$((problems + 1)); }
    moved=$((moved + n))
    if [ $((regions % 100)) -eq 0 ]; then echo "  $regions regions, $moved VOTables"; fi
done

if [ "$DRY" = "--dry-run" ]; then
    echo "dry run: $regions region folders, $moved VOTables would be moved"
else
    echo "done: $regions region folders, $moved VOTables; problems: $problems"
    echo "now: $(find "$VODIR" -maxdepth 1 -type d -name 'region_*' | wc -l) region_* folders," \
         "$(find "$VODIR" -mindepth 2 -maxdepth 2 -name '*.vot' | wc -l) VOTables directly inside them"
fi
[ "$problems" -eq 0 ]
