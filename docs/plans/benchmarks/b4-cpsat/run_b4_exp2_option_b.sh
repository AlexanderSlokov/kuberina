#!/usr/bin/env bash
set -euo pipefail

# Resumable IEEE SMC 2027 Option B benchmark runner (equal 8-thread parity).
# Usage:
#   bash docs/plans/benchmarks/b4-cpsat/run_b4_exp2_option_b.sh          # runs seeds 43..51, skipping done
#   bash docs/plans/benchmarks/b4-cpsat/run_b4_exp2_option_b.sh 43 44    # runs only seeds 43 and 44

export PATH="/home/stella/.cargo/bin:/home/stella/.local/bin:/usr/bin:/bin"
# Match Kuberina Rust Rayon thread pool to OR-Tools CP-SAT --threads 8.
export RAYON_NUM_THREADS=8

REPO="/mnt/d/naughtian/kuberina"
BENCH="$REPO/bench"
OUT_ROOT="$REPO/docs/plans/benchmarks/b4-cpsat/exp2-test-seeds"
TMP_ROOT="/tmp/b4-exp2-option-b"
SOLVER="$REPO/engine/target/release/kuberina-engine"
KUB="$REPO/bin/kuberina"
SHA_FILE="$REPO/docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/instances.sha256"

if [ "$#" -gt 0 ]; then
  SEEDS=("$@")
else
  SEEDS=(43 44 45 46 47 48 49 50 51)
fi

mkdir -p "$OUT_ROOT" "$TMP_ROOT"

strip_metrics() {
  local src="$1"
  local dst="$2"
  python3 - "$src" "$dst" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
data.pop("assignment", None)
data.pop("card_loads", None)
Path(sys.argv[2]).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
}

for s in "${SEEDS[@]}"; do
  dst="$OUT_ROOT/seed${s}"
  tmp="$TMP_ROOT/seed${s}"
  if [ -f "$dst/comparison.json" ]; then
    echo "[skip] seed${s} already completed ($dst/comparison.json)"
    continue
  fi

  infra="$BENCH/alibaba/out/seed${s}/infra.yaml"
  work="$BENCH/alibaba/out/seed${s}/workloads.yaml"
  if [ ! -f "$infra" ] || [ ! -f "$work" ]; then
    echo "[error] missing seed${s} IR files at $BENCH/alibaba/out/seed${s}; run alibaba.adapter first" >&2
    exit 1
  fi

  echo "=== [seed${s}] verifying SHA-256 $(date -u +%H:%M:%S) ==="
  (cd "$REPO" && tr -d '\r' < "$SHA_FILE" | grep -E "bench/alibaba/out/seed${s}/(infra|workloads)\.yaml$" | sha256sum -c -)

  rm -rf "$tmp"
  mkdir -p "$tmp" "$dst"

  echo "=== [seed${s}] running kuberina_phase1, kuberina_ga, cpsat_pop (k=32, w=2, 300s, threads=8) ==="
  (
    cd "$BENCH"
    uv run --with pyyaml --with ortools python -m cpsat.cli compare \
      --infra "$infra" --workloads "$work" \
      --out-dir "$tmp" \
      --solver "$SOLVER" --kuberina "$KUB" \
      --admission free \
      --modes kuberina_phase1,kuberina_ga,cpsat_pop \
      --budgets 300 --threads 8 --partitions 32 --seed "$s"
  )

  for name in kuberina_phase1 kuberina_ga cpsat_pop_300s; do
    bp="$tmp/$name/blueprint.yaml"
    if [ -f "$bp" ]; then
      "$KUB" check --no-color --infra "$infra" --workloads "$work" --blueprint "$bp" \
        > "$dst/check_${name}.txt"
    fi
  done

  cp "$tmp/comparison.json" "$dst/comparison.json"
  cp "$tmp/summary.md" "$dst/summary.md"
  if [ -f "$tmp/cpsat_pop_300s/metrics.json" ]; then
    strip_metrics "$tmp/cpsat_pop_300s/metrics.json" "$dst/pop300_metrics.json"
  fi
  rm -rf "$tmp"
  echo "=== [seed${s}] DONE $(date -u +%H:%M:%S) ==="
done

echo "=== Option B requested seeds complete $(date -u +%H:%M:%S) ==="
