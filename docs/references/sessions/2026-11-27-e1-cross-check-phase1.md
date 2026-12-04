# Session record — E1 cross-check, Phase 1 search, and seed-43 cells — 2026-11-27

**Backlog items:** X-7, X-6 · **Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24)
**Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`, Stages 6 and 6a
**Kuberina commit:** `a342ec4`, whose `solver/src` is identical to `7da3068`, with the
uncommitted `bench/alibaba/prefix_search.py` that the next commit adds.
**Instance:** seed 42, as in `2026-11-27-free-admission-from-walk.md`.
**Simulator:** `hkust-adsl/kubernetes-scheduler-simulator` at `8f3d641`, built with Go
1.26.1, Python 3.10.20, pandas 2.0.1.
**Host:** Linux 7.0.0-44-generic x86_64, 8 vCPU, 13 GiB RAM.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/x7-seed42/` and
`docs/plans/benchmarks/alibaba-gpu-v2023/x6-simulator/`.

## What was measured

This session was stopped before either task finished. It records what completed:

1. The X-7 binary search with Phase 1 alone (`--no-ga`), complete.
1. The first probe of the X-7 binary search with the GA. The second probe, at 6,237 Pods,
   was stopped, and its output is not kept.
1. Two of the 27 simulator cells for seeds 43 to 51. The third cell, Random on seed 43,
   was stopped, and its output was deleted.

## Commands

From `bench/`, with the solver pinned to 4 of the 8 vCPU:

```shell
taskset -c 4-7 uv run --with pyyaml python -m alibaba.prefix_search \
    --infra alibaba/out/seed42/infra.yaml --workloads alibaba/out/seed42/workloads.yaml \
    --solver ../solver/target/release/kuberina-solver --out <out-dir>
```

where `<out-dir>` is the directory for the probes. Each probe plans the first k Pods in
arrival order from scratch, without admission. Its verdict is the solver's: exit status 0
with `FEASIBLE`, or 1 with `INFEASIBLE`. The upper bound is the shortest prefix whose GPU
demand exceeds the 6,212,000 milli-GPU of the cluster: 8,317 Pods, so no solve probes it.

The simulator cells ran from the simulator root with
`docs/plans/benchmarks/alibaba-gpu-v2023/x6-simulator/run_cell.sh`, two at a time, pinned
to the other 4 vCPU, with `GODEBUG=randseednop=0`. The cell lines are copied from the
upstream `expected_run_scripts_0511.sh`.

## Results

### Phase 1 alone

The following table lists the 13 probes in the order the search made them:

| Prefix length | Verdict | Seed fitness | Wall clock |
|---|---|---|---|
| 4,158 | feasible | 142,641.8654 | 0.18 s |
| 6,237 | feasible | 219,556.5858 | 0.33 s |
| 7,277 | infeasible | 19,600,071.9384 | 0.33 s |
| 6,757 | feasible | 238,569.6027 | 0.30 s |
| 7,017 | feasible | 255,112.9779 | 0.37 s |
| 7,147 | feasible | 270,766.8694 | 0.34 s |
| 7,212 | feasible | 271,028.6861 | 0.35 s |
| 7,244 | feasible | 273,554.4371 | 0.35 s |
| 7,260 | infeasible | 13,496,603.5107 | 0.35 s |
| 7,252 | infeasible | 5,215,040.1552 | 0.33 s |
| 7,248 | infeasible | 2,048,781.0808 | 0.37 s |
| 7,246 | infeasible | 1,275,728.2565 | 0.35 s |
| 7,245 | feasible | 273,537.4372 | 0.38 s |

FFD places the first 7,245 Pods in full and fails the first 7,246. No probed pair breaks
monotonicity: every feasible prefix is shorter than every infeasible one.

### Phase 1 with the GA

The probe at 4,158 Pods was feasible. The GA stopped early at generation 404 of 1,000,
after 397.15 s in Phase 2 and 397.33 s for the whole solve.

### Simulator cells for seed 43

The following table lists the two cells that finished:

| Policy | Wall clock | Peak memory | Exit status |
|---|---|---|---|
| 06-FGD | 2,706.58 s | 3,014,464 KB | 0 |
| 05-BestFit | 2,649.53 s | 2,555,972 KB | 0 |

## Findings

- **FFD alone stops earlier than the walk.** Planned from scratch, FFD fails at a prefix
  of 7,246 Pods. On the same instance, the walk without repair first rejects at arrival
  index 7,653, and the walk with repair at 7,775
  (`2026-11-08-ga-moves-within-capacity.md`). The GA-based boundary decides the ADR-0003
  verdict and is not measured yet.
- **One GA probe costs about 400 s on 4 vCPU.** The search with the GA needs about 13
  probes, so it takes about 1.5 hours.
- **A simulator cell costs about 45 minutes** with two cells on 4 vCPU, against about 36
  minutes for three cells on 8 vCPU in `2026-10-31-fgd-simulator-calibration.md`.

## Not done in this session

- The X-7 search with the GA. The tool keeps its probe cache in memory, so a restart
  solves every probe again.
- The other 25 simulator cells: Random on seed 43, and seeds 44 to 51.
