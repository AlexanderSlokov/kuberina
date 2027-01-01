#!/usr/bin/env bash
set -euo pipefail

export PATH="/home/stella/.cargo/bin:/home/stella/.local/bin:/usr/bin:/bin"
REPO="/mnt/d/naughtian/kuberina"
BENCH="$REPO/bench"
OUT="/tmp/b4-official"
SOLVER="$REPO/engine/target/release/kuberina-engine"
KUB="$REPO/bin/kuberina"
IRINA_I="$REPO/engine/testdata/irina_infra.yaml"
IRINA_W="$REPO/engine/testdata/irina_workloads.yaml"

mkdir -p "$OUT/irina_checks"
cd "$BENCH"

echo "=== EXP 2A: MSC Irina k=16 (1s, 30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$IRINA_I" --workloads "$IRINA_W" \
  --out-dir "$OUT/irina_k16" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes kuberina_phase1,kuberina_ga,cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 16 --seed 42

echo "=== EXP 2B: MSC Irina k=32 (1s, 30s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$IRINA_I" --workloads "$IRINA_W" \
  --out-dir "$OUT/irina_k32" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 1,30 --threads 8 --partitions 32 --seed 42

echo "=== EXP 2C: MSC Irina kuberina check logs ==="
for name in kuberina_phase1 kuberina_ga cpsat_pop_30s cpsat_pop_300s; do
  bp="$OUT/irina_k16/$name/blueprint.yaml"
  if [ -f "$bp" ]; then
    "$KUB" check --no-color --infra "$IRINA_I" --workloads "$IRINA_W" --blueprint "$bp" \
      > "$OUT/irina_checks/${name}.txt" 2>&1 || true
  fi
done
if [ -f "$OUT/irina_k32/cpsat_pop_30s/blueprint.yaml" ]; then
  "$KUB" check --no-color --infra "$IRINA_I" --workloads "$IRINA_W" \
    --blueprint "$OUT/irina_k32/cpsat_pop_30s/blueprint.yaml" \
    > "$OUT/irina_checks/cpsat_pop_k32_30s.txt" 2>&1 || true
fi

echo "=== EXP 2D: MSC Irina monolithic scaling probe (timeout 180s) $(date -u +%H:%M:%S) ==="
mkdir -p "$OUT/irina_mono_probe"
set +e
/usr/bin/time -f "MAXRSS_KB=%M WALL_S=%e" -o "$OUT/irina_mono_probe/time.txt" \
  timeout -k 10 180 uv run --with pyyaml --with ortools python -m cpsat.cli solve \
  --infra "$IRINA_I" --workloads "$IRINA_W" \
  --out "$OUT/irina_mono_probe/blueprint.yaml" \
  --mode monolithic --admission free --time-limit 30 --threads 8 --seed 42 \
  --metrics-out "$OUT/irina_mono_probe/metrics.json" \
  > "$OUT/irina_mono_probe/stdout.txt" 2> "$OUT/irina_mono_probe/stderr.txt"
PROBE_EC=$?
set -e
echo "irina_mono_probe exit_code=$PROBE_EC" | tee "$OUT/irina_mono_probe/exit.txt"
cat "$OUT/irina_mono_probe/time.txt" || true

echo "=== EXP 2 COMPLETE $(date -u +%H:%M:%S) ==="
