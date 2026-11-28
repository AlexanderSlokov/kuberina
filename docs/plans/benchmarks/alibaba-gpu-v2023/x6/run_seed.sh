#!/usr/bin/env bash
# X-6: one seed's instance, its four solves (E1 without and with repair, E2, E3), the
# inspector on each blueprint, and the E1/E2 figures. Usage: run_seed.sh <seed> <work-dir>
# Run from anywhere; pin it with taskset. Seed 42's E3 is X-10 (x10-seed42/), so it is skipped.
set -u
seed="$1"; work="$2"
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
bench="$repo/docs/plans/benchmarks/alibaba-gpu-v2023"
logs="$bench/x6-simulator/seed$seed"; [ "$seed" = 42 ] && logs="$bench/x1-seed42"
instance="$repo/bench/alibaba/out/seed$seed"; dest="$bench/x6/seed$seed"
solver="$repo/solver/target/release/kuberina-solver"
mkdir -p "$work" "$dest"

(cd "$repo/bench" && uv run -q --with pyyaml python -m alibaba.adapter \
    --nodes alibaba/data/openb_node_list_gpu_node.csv --pods alibaba/data/openb_pod_list_default.csv \
    --log "FGD=$logs/06-FGD/simon.log.gz" --log "BestFit=$logs/05-BestFit/simon.log.gz" \
    --log "Random=$logs/01-Random/simon.log.gz" --out "$instance") > "$dest/adapter.txt" 2>&1 || exit 1
sha256sum "$instance"/infra.yaml "$instance"/workloads.yaml > "$dest/instance.sha256"

solve() {  # solve <name> <solver flags...>
    local name="$1"; shift
    local dir="$work/$name"; mkdir -p "$dir" "$dest/$name"
    (cd "$dir" && /usr/bin/time -o time.txt -f "%e s, %M KB" "$solver" plan \
        --infra "$instance/infra.yaml" --workloads "$instance/workloads.yaml" "$@" \
        > console.txt 2> stderr.txt; echo $? > exit_status.txt)
    (cd "$repo" && uv run -q --with pyyaml python inspector/inspector.py --infra "$instance/infra.yaml" \
        --workloads "$instance/workloads.yaml" --solution "$dir/kuberina_solution.yaml" \
        --output "$dir/dashboard.html" > "$dir/inspector.txt" 2> "$dir/inspector_stderr.txt")
    cp "$dir"/{console.txt,stderr.txt,exit_status.txt,time.txt,inspector.txt,inspector_stderr.txt} "$dest/$name/"
    gzip -9 -c "$dir/kuberina_solution.yaml" > "$dest/$name/kuberina_solution.yaml.gz"
}

solve e1-no-repair --admission in-order --no-repair --no-ga
solve e1-repair --admission in-order --no-ga
solve e2 --admission in-order
blueprints=(--blueprint "e1-no-repair=$work/e1-no-repair/kuberina_solution.yaml"
            --blueprint "e1-repair=$work/e1-repair/kuberina_solution.yaml"
            --blueprint "e2=$work/e2/kuberina_solution.yaml")
if [ "$seed" = 42 ]; then
    gzip -dc "$bench/x10-seed42/kuberina_solution.yaml.gz" > "$work/x10.yaml"
    blueprints+=(--blueprint "e3=$work/x10.yaml")
else
    solve e3 --admission free
    blueprints+=(--blueprint "e3=$work/e3/kuberina_solution.yaml")
fi
(cd "$repo/bench" && uv run -q --with pyyaml python -m alibaba.rejection_metrics \
    --sequence "$instance/sequence.csv" --infra "$instance/infra.yaml" "${blueprints[@]}") > "$dest/metrics.json"
echo "$(date -Is) seed=$seed done" >> "$bench/x6/progress.txt"
