#!/usr/bin/env bash
set -euo pipefail

export PATH="/home/stella/.cargo/bin:/home/stella/.local/bin:/usr/bin:/bin"
REPO="/mnt/d/naughtian/kuberina"
BENCH="$REPO/bench"
OUT="/tmp/b4-official"
SOLVER="$REPO/engine/target/release/kuberina-engine"
KUB="$REPO/bin/kuberina"

mkdir -p "$OUT"
cd "$BENCH"

echo "=== EXP 1A: sub50 5 seeds (42..46), 1s & 30s ==="
for seed in 42 43 44 45 46; do
  echo "--- sub50 seed=$seed $(date -u +%H:%M:%S) ---"
  uv run --with pyyaml --with ortools python -m cpsat.cli sample-subcluster \
    --infra alibaba/out/seed42/infra.yaml \
    --workloads alibaba/out/seed42/workloads.yaml \
    --out-dir "alibaba/out/sub50_s${seed}" \
    --nodes 50 --load-percent 130 --seed "$seed"
  uv run --with pyyaml --with ortools python -m cpsat.cli compare \
    --infra "alibaba/out/sub50_s${seed}/infra.yaml" \
    --workloads "alibaba/out/sub50_s${seed}/workloads.yaml" \
    --out-dir "$OUT/sub50_s${seed}" \
    --solver "$SOLVER" --kuberina "$KUB" \
    --admission free --modes kuberina_phase1,kuberina_ga,cpsat_monolithic,cpsat_pop \
    --budgets 1,30 --threads 8 --partitions 4 --seed "$seed"
done

echo "=== EXP 1B: sub50_s42 verify GA blueprint in CP-SAT ==="
uv run --with pyyaml --with ortools python -m cpsat.cli solve \
  --infra alibaba/out/sub50_s42/infra.yaml \
  --workloads alibaba/out/sub50_s42/workloads.yaml \
  --out "$OUT/sub50_s42_verify_ga.yaml" \
  --mode monolithic --admission free \
  --verify-blueprint "$OUT/sub50_s42/kuberina_ga/blueprint.yaml" \
  --time-limit 30 --threads 8 \
  --metrics-out "$OUT/sub50_s42_verify_ga.json"

echo "=== EXP 1C: sub50_s42 monolithic 300s oracle $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra alibaba/out/sub50_s42/infra.yaml \
  --workloads alibaba/out/sub50_s42/workloads.yaml \
  --out-dir "$OUT/sub50_s42_300s" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_monolithic \
  --budgets 300 --threads 8 --seed 42

echo "=== EXP 1D: sub100_s42 1s, 30s, 300s $(date -u +%H:%M:%S) ==="
uv run --with pyyaml --with ortools python -m cpsat.cli sample-subcluster \
  --infra alibaba/out/seed42/infra.yaml \
  --workloads alibaba/out/seed42/workloads.yaml \
  --out-dir alibaba/out/sub100_s42 \
  --nodes 100 --load-percent 130 --seed 42

uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra alibaba/out/sub100_s42/infra.yaml \
  --workloads alibaba/out/sub100_s42/workloads.yaml \
  --out-dir "$OUT/sub100_s42" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes kuberina_phase1,kuberina_ga,cpsat_monolithic,cpsat_pop \
  --budgets 1,30 --threads 8 --partitions 8 --seed 42

uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra alibaba/out/sub100_s42/infra.yaml \
  --workloads alibaba/out/sub100_s42/workloads.yaml \
  --out-dir "$OUT/sub100_s42_300s" \
  --solver "$SOLVER" --kuberina "$KUB" \
  --admission free --modes cpsat_monolithic \
  --budgets 300 --threads 8 --seed 42

echo "=== EXP 1 COMPLETE $(date -u +%H:%M:%S) ==="
