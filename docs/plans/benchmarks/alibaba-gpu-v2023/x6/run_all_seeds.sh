#!/usr/bin/env bash
# Runs run_seed.sh for seeds 42-51 in order, one at a time, each once its three simulator
# cells are logged in x6-simulator/cells_seeds43-51.time. Usage: run_all_seeds.sh <work-dir> [wait-file]
# When wait-file is given, it starts after that file exists (the X-7 search on the same cores).
set -u
work="$1"; wait_for="${2:-}"
here=$(cd "$(dirname "$0")" && pwd); times="$here/../x6-simulator/cells_seeds43-51.time"
while [ -n "$wait_for" ] && [ ! -s "$wait_for" ]; do sleep 60; done
for seed in 42 43 44 45 46 47 48 49 50 51; do
    while [ "$seed" != 42 ] && [ "$(grep -c "seed=$seed .*exit=0" "$times" 2>/dev/null)" -lt 3 ]; do sleep 60; done
    echo "$(date -Is) seed=$seed start" >> "$here/progress.txt"
    "$here/run_seed.sh" "$seed" "$work/seed$seed" || echo "$(date -Is) seed=$seed FAILED" >> "$here/progress.txt"
done
