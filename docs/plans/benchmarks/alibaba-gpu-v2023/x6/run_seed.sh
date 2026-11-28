#!/usr/bin/env bash
# X-6 (plan decision 15): one seed's snapshot, Kuberina's snapshot solve (--admission free),
# the inspector on its blueprint, and its GPU allocation. Usage: run_seed.sh <seed> <work-dir>
# Run from anywhere; pin it with taskset. Seed 42's solve is X-10 (x10-seed42/), so it is
# reused; its adapter run checks that the snapshot still hashes as recorded.
set -u
seed="$1"; work="$2"
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
bench="$repo/docs/plans/benchmarks/alibaba-gpu-v2023"
logs="$bench/x6-simulator/seed$seed"; [ "$seed" = 42 ] && logs="$bench/x1-seed42"
instance="$repo/bench/alibaba/out/seed$seed"; dest="$bench/x6/seed$seed"
solver="$repo/solver/target/release/kuberina-solver"
mkdir -p "$work" "$dest"

# Every policy log of the seed offers the same Pods in the same order; the adapter checks it.
# The order FGD, BestFit, Random is fixed: the adapter names the logs in the files it writes,
# so a different order changes the seed-42 hashes.
log_args=()
for policy_dir in 06-FGD 05-BestFit 01-Random; do
    log="$logs/$policy_dir/simon.log.gz"
    [ -f "$log" ] && log_args+=(--log "${policy_dir#0?-}=$log")
done
(cd "$repo/bench" && uv run -q --with pyyaml python -m alibaba.adapter \
    --nodes alibaba/data/openb_node_list_gpu_node.csv --pods alibaba/data/openb_pod_list_default.csv \
    "${log_args[@]}" --out "$instance") > "$dest/adapter.txt" 2>&1 || exit 1
(cd "$instance" && sha256sum infra.yaml workloads.yaml) > "$dest/instance.sha256"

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

if [ "$seed" = 42 ]; then
    gzip -dc "$bench/x10-seed42/kuberina_solution.yaml.gz" > "$work/snapshot.yaml"
    blueprint="$work/snapshot.yaml"
else
    solve snapshot --admission free
    blueprint="$work/snapshot/kuberina_solution.yaml"
fi
(cd "$repo/bench" && uv run -q --with pyyaml python -m alibaba.rejection_metrics \
    --sequence "$instance/sequence.csv" --infra "$instance/infra.yaml" \
    --blueprint "snapshot=$blueprint") > "$dest/metrics.json"
echo "$(date -Is) seed=$seed done" >> "$bench/x6/progress.txt"
