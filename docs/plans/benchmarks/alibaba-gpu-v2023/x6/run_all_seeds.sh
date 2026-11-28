#!/usr/bin/env bash
# Runs run_seed.sh for seeds 42-51 in order, one at a time, each once its FGD simulator
# cell is logged in x6-simulator/cells_seeds43-51.time; that cell supplies the snapshot.
# Usage: run_all_seeds.sh <work-dir>
# A failed cell never logs exit=0, so the wait gives up after 3 hours and records it.
set -u
work="$1"
here=$(cd "$(dirname "$0")" && pwd); times="$here/../x6-simulator/cells_seeds43-51.time"
for seed in 42 43 44 45 46 47 48 49 50 51; do
    waited=0
    while [ "$seed" != 42 ] && ! grep -q "seed=$seed policy=06-FGD .*exit=0" "$times" 2>/dev/null; do
        [ "$waited" -ge 180 ] && break
        sleep 60; waited=$((waited + 1))
    done
    if [ "$seed" != 42 ] && ! grep -q "seed=$seed policy=06-FGD .*exit=0" "$times"; then
        echo "$(date -Is) seed=$seed NO-SNAPSHOT" >> "$here/progress.txt"; continue
    fi
    echo "$(date -Is) seed=$seed start" >> "$here/progress.txt"
    "$here/run_seed.sh" "$seed" "$work/seed$seed" || echo "$(date -Is) seed=$seed FAILED" >> "$here/progress.txt"
done
