#!/usr/bin/env bash
# Runs one simulator cell, times it, and copies its outputs into the repository.
set -u
line="$1"; F="$2"; R="$3"
cd "$F"
rel=$(sed -E 's/^EXPDIR="([^"]+)".*/\1/' <<<"$line")
policy=$(cut -d/ -f4 <<<"$rel"); seed=$(cut -d/ -f6 <<<"$rel")
start=$(date -Is)
tf=$(mktemp)
/usr/bin/time -o "$tf" -f "%e s wall, %M KB maxrss" bash -c "$line" > /dev/null 2>&1
code=$?
t=$(tail -1 "$tf"); rm -f "$tf"
dest="$R/seed$seed/$policy"; mkdir -p "$dest"
cp "$rel"/analysis_allo.csv "$rel"/analysis_fail.out "$rel"/*.yaml "$dest"/ 2>/dev/null
gzip -9 -c "$rel"/*.log > "$dest/simon.log.gz"
tail -40 "$rel/terminal.out" > "$dest/terminal-tail.out"
echo "$start seed=$seed policy=$policy $t exit=$code" >> "$R/cells_seeds43-51.time"
