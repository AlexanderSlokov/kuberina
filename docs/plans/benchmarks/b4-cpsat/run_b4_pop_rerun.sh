#!/usr/bin/env bash
set -euo pipefail

export PATH="/home/stella/.cargo/bin:/home/stella/.local/bin:/usr/bin:/bin"
REPO="/mnt/d/naughtian/kuberina"
BENCH="$REPO/bench"
OUT="/tmp/b4-pop-v2"
SOLVER="$REPO/engine/target/release/kuberina-engine"
KUB="$REPO/bin/kuberina"
IRINA_I="$REPO/engine/testdata/irina_infra.yaml"
IRINA_W="$REPO/engine/testdata/irina_workloads.yaml"
ALI_I="$BENCH/alibaba/out/seed42/infra.yaml"
ALI_W="$BENCH/alibaba/out/seed42/workloads.yaml"

mkdir -p "$OUT/checks"
cd "$BENCH"

echo "=== POP V2 1: sub100_s42 k=8 (1s, 30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra alibaba/out/sub100_s42/infra.yaml \
  --workloads alibaba/out/sub100_s42/workloads.yaml \
  --out-dir "$OUT/sub100_k8" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 8 --seed 42

echo "=== POP V2 2: MSC Irina k=16 (1s, 30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$IRINA_I" --workloads "$IRINA_W" \
  --out-dir "$OUT/irina_k16" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 16 --seed 42

echo "=== POP V2 3: MSC Irina k=32 (1s, 30s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$IRINA_I" --workloads "$IRINA_W" \
  --out-dir "$OUT/irina_k32" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 1,30 --threads 8 --partitions 32 --seed 42

for tag in "irina_k16:cpsat_pop_30s" "irina_k16:cpsat_pop_300s" "irina_k32:cpsat_pop_30s"; do
  dir="${tag%%:*}"; sub="${tag##*:}"
  bp="$OUT/$dir/$sub/blueprint.yaml"
  if [ -f "$bp" ]; then
    "$KUB" check --no-color --infra "$IRINA_I" --workloads "$IRINA_W" --blueprint "$bp" \
      > "$OUT/checks/${dir}_${sub}.txt" 2>&1 || true
  fi
done

echo "=== POP V2 4: Full Alibaba k=32 (1s, 30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$ALI_I" --workloads "$ALI_W" \
  --out-dir "$OUT/alibaba_k32" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 32 --seed 42

echo "=== POP V2 5: Full Alibaba k=16 (30s, 300s) $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra "$ALI_I" --workloads "$ALI_W" \
  --out-dir "$OUT/alibaba_k16" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_pop \
  --budgets 30,300 --threads 8 --partitions 16 --seed 42

for tag in "alibaba_k32:cpsat_pop_30s" "alibaba_k32:cpsat_pop_300s" "alibaba_k16:cpsat_pop_30s" "alibaba_k16:cpsat_pop_300s"; do
  dir="${tag%%:*}"; sub="${tag##*:}"
  bp="$OUT/$dir/$sub/blueprint.yaml"
  if [ -f "$bp" ]; then
    "$KUB" check --no-color --infra "$ALI_I" --workloads "$ALI_W" --blueprint "$bp" \
      > "$OUT/checks/${dir}_${sub}.txt" 2>&1 || true
  fi
done

echo "=== POP V2 COMPLETE $(date -u +%H:%M:%S) ==="
