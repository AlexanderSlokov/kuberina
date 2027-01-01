#!/usr/bin/env bash
set -euo pipefail

export PATH="/home/stella/.cargo/bin:/home/stella/.local/bin:/usr/bin:/bin"
REPO="/mnt/d/naughtian/kuberina"
BENCH="$REPO/bench"
OUT="/tmp/b4-official"
SOLVER="$REPO/engine/target/release/kuberina-engine"
KUB="$REPO/bin/kuberina"
ALI_I="$BENCH/alibaba/out/seed42/infra.yaml"
ALI_W="$BENCH/alibaba/out/seed42/workloads.yaml"

mkdir -p "$OUT/alibaba_checks"
cd "$BENCH"

echo "=== EXP 3A: Alibaba full k=32 (1s, 30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$ALI_I" --workloads "$ALI_W" \
  --out-dir "$OUT/alibaba_full_k32" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes kuberina_phase1,kuberina_ga,cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 32 --seed 42

echo "=== EXP 3B: Alibaba full k=16 (30s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$ALI_I" --workloads "$ALI_W" \
  --out-dir "$OUT/alibaba_full_k16" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 30 --threads 8 --partitions 16 --seed 42

echo "=== EXP 3C: Alibaba kuberina check logs ==="
for name in kuberina_phase1 kuberina_ga cpsat_pop_30s cpsat_pop_300s; do
  bp="$OUT/alibaba_full_k32/$name/blueprint.yaml"
  if [ -f "$bp" ]; then
    "$KUB" check --no-color --infra "$ALI_I" --workloads "$ALI_W" --blueprint "$bp" \
      > "$OUT/alibaba_checks/${name}.txt" 2>&1 || true
  fi
done

echo "=== EXP 3D: Alibaba full monolithic scaling probe (timeout 120s) $(date -u +%H:%M:%S) ==="
mkdir -p "$OUT/alibaba_mono_probe"
set +e
/usr/bin/time -f "MAXRSS_KB=%M WALL_S=%e" -o "$OUT/alibaba_mono_probe/time.txt" \
  timeout -k 10 120 uv run --with pyyaml --with ortools python -m cpsat.cli solve \
  --infra "$ALI_I" --workloads "$ALI_W" \
  --out "$OUT/alibaba_mono_probe/blueprint.yaml" \
  --mode monolithic --admission free --time-limit 30 --threads 8 --seed 42 \
  --metrics-out "$OUT/alibaba_mono_probe/metrics.json" \
  > "$OUT/alibaba_mono_probe/stdout.txt" 2> "$OUT/alibaba_mono_probe/stderr.txt"
PROBE_EC=$?
set -e
echo "alibaba_mono_probe exit_code=$PROBE_EC" | tee "$OUT/alibaba_mono_probe/exit.txt"
cat "$OUT/alibaba_mono_probe/time.txt" || true

echo "=== EXP 3 COMPLETE $(date -u +%H:%M:%S) ==="
