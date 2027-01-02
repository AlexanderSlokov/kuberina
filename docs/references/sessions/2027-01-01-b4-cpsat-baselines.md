# Session record — `B-4` OR-Tools CP-SAT and POP + CP-SAT offline baselines

**Date:** 2027-01-01
**Commit:** `c29f4b9` (`kuberina_*` and `cpsat_monolithic`); `POP v2` (`min_sub_workers=2`)
measured after updating `bench/cpsat/pop_solver.py` (see §5.1).
**Raw logs:** [docs/plans/benchmarks/b4-cpsat/](../../plans/benchmarks/b4-cpsat/)
**Related decision:** [ADR-0004](../../explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md)

## 1. What we measured

We compared `kuberina-engine` (`kuberina_phase1` with `--no-ga`, and `kuberina_ga` with
Phase 1 + Phase 2 GA) against two open-source `Google OR-Tools CP-SAT` (`9.15.6755`)
offline baselines implemented in `bench/cpsat/`:

1. `cpsat_monolithic`: symmetry-broken monolithic `CP-SAT` with exact whole-GPU vs
   fractional-GPU card decomposition (`gpuDevices` / `gpuMilli`), 8D scaled capacities,
   Pod groups (`min_members`, `colocate`, `group.nodeSelector`), and soft affinity and
   topology spread terms.
2. `cpsat_pop`: `POP + CP-SAT` (SOSP '21), which splits nodes and Pods into `k`
   partitions while keeping Pod group members together, runs wave-budgeted parallel
   sub-problems, and runs a guarded global residual pass with remaining per-card
   capacities and `prior_assignment` gang locking.

All runs used `--admission free` and `--threads 8` for CP-SAT. Every `FEASIBLE`
blueprint passed independent verification via `bin/kuberina check --no-color` with zero
hard constraint violations. Peak resident memory (RSS) was measured per subprocess with
`/usr/bin/time -f "%M"` on Linux (WSL).

## 2. Environment

- **CPU:** `13th Gen Intel(R) Core(TM) i5-13420H` (`12` logical CPUs)
- **Memory:** `7,758 MiB` RAM + `2,048 MiB` swap (WSL Linux)
- **Binaries:** `engine/target/release/kuberina-engine`, `bin/kuberina`
- **Python solver:** `Google OR-Tools 9.15.6755` via `uv run --with pyyaml --with ortools`

## 3. Commands

```bash
# Experiment 1: 5-seed sub50 (1s, 30s), GA model verification, sub50 300s, sub100 (1s, 30s, 300s)
for seed in 42 43 44 45 46; do
  uv run --with pyyaml --with ortools python -m cpsat.cli sample-subcluster \
    --infra alibaba/out/seed42/infra.yaml --workloads alibaba/out/seed42/workloads.yaml \
    --out-dir "alibaba/out/sub50_s${seed}" --nodes 50 --load-percent 130 --seed "$seed"
  uv run --with pyyaml --with ortools python -m cpsat.cli compare \
    --infra "alibaba/out/sub50_s${seed}/infra.yaml" \
    --workloads "alibaba/out/sub50_s${seed}/workloads.yaml" \
    --out-dir "/tmp/b4-official/sub50_s${seed}" \
    --solver ../engine/target/release/kuberina-engine --kuberina ../bin/kuberina \
    --admission free --modes kuberina_phase1,kuberina_ga,cpsat_monolithic,cpsat_pop \
    --budgets 1,30 --threads 8 --partitions 4 --seed "$seed"
done

# Experiment 2: MSC Irina (620 nodes, 2,722 Pods, 4 gangs)
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra ../engine/testdata/irina_infra.yaml \
  --workloads ../engine/testdata/irina_workloads.yaml \
  --out-dir /tmp/b4-official/irina_k16 \
  --solver ../engine/target/release/kuberina-engine --kuberina ../bin/kuberina \
  --admission free --modes kuberina_phase1,kuberina_ga,cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 16 --seed 42

# Experiment 3: Full Alibaba seed 42 (1,213 nodes, 6,212 GPUs, 10,866 Pods)
uv run --with pyyaml --with ortools python -m cpsat.cli compare \
  --infra alibaba/out/seed42/infra.yaml --workloads alibaba/out/seed42/workloads.yaml \
  --out-dir /tmp/b4-official/alibaba_full_k32 \
  --solver ../engine/target/release/kuberina-engine --kuberina ../bin/kuberina \
  --admission free --modes kuberina_phase1,kuberina_ga,cpsat_pop \
  --budgets 1,30,300 --threads 8 --partitions 32 --seed 42
```

Exact shell scripts used for all three experiments and guarded monolithic probes are
archived alongside the raw summary logs in `docs/plans/benchmarks/b4-cpsat/`.

## 4. Results

### 4.1 Five-seed 50-node Alibaba sub-clusters (`259` GPUs each, 130% demand)

| Seed | Pods | `kuberina_phase1` GPU (%) | `kuberina_ga` GPU (%) | `cpsat_monolithic` 30s GPU (%) | `cpsat_pop` `k=4` 30s GPU (%) | `ga` RSS (MiB) | `mono` 30s RSS (MiB) | `pop` 30s RSS (MiB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 | 501 | 253.16 (97.75%) | 258.12 (99.66%) | 255.12 (98.50%) | 254.85 (98.40%) | 29.89 | 1,918.52 | 333.25 |
| 43 | 1,789 | 256.20 (98.92%) | 258.84 (99.94%) | 258.00 (99.61%) | 252.08 (97.33%) | 64.82 | 2,808.54 | 514.89 |
| 44 | 1,800 | 252.04 (97.31%) | 257.79 (99.53%) | 254.85 (98.40%) | 253.35 (97.82%) | 64.03 | 2,971.89 | 521.94 |
| 45 | 1,815 | 249.21 (96.22%) | 256.55 (99.05%) | 163.57 (63.15%) | 250.22 (96.61%) | 66.06 | 2,966.03 | 556.25 |
| 46 | 1,819 | 252.62 (97.54%) | 257.22 (99.31%) | 204.04 (78.78%) | 245.65 (94.85%) | 64.73 | 3,024.90 | 551.26 |

**Five-seed medians (range):**

- `kuberina_phase1`: `97.54%` (`96.22%–98.92%`)
- `kuberina_ga`: `99.53%` (`99.05%–99.94%`), median RSS `64.73 MiB`
- `cpsat_monolithic` (30 s): `98.40%` (`63.15%–99.61%`), median RSS `2,966.03 MiB`
- `cpsat_pop` (`k=4`, 30 s): `97.33%` (`94.85%–98.40%`), median RSS `521.94 MiB`

**Model-equivalence check (`sub50_s42`):** Locking `cpsat_monolithic` to the exact
`kuberina_ga` blueprint (`357` Pods, `258.12` GPUs) returned `status: "OPTIMAL"`,
`feasible: true`, `objective: 4637114676.0` in `0.2877 s` (`build_seconds: 0.5841 s`,
`peak_rss_mb: 227.87 MiB`). Both solvers enforce the same feasible set.

**Extended `sub50_s42` 300 s run:** `cpsat_monolithic` placed `371` Pods and
`257.74` GPUs (`99.51%`, `gap: 1.5983%`) in `300.1736 s` using `4,116.3 MiB` RSS.

Note on Pod count variation: `sample_subcluster` stops when GPU demand reaches `130%`
of the sampled node capacity. On seed 42, large multi-GPU Pods filled the budget in
`501` Pods; on seeds 43–46, random order selected more small/fractional Pods first
(`1,789–1,819` Pods). All five seeds had identical GPU capacity (`259` GPUs).

### 4.2 100-node Alibaba sub-cluster (`sub100_s42`, `512` GPUs, `2,218` Pods)

| Mode | Budget (s) | Status | Placed | Unplaced | Active nodes | GPU placed (`/ 512`) | Wall (s) | Peak RSS (MiB) | Gap (%) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `kuberina_phase1` | - | `FEASIBLE` | 609 | 1,609 | 100 | 494.65 (96.61%) | 0.0515 | 9.22 | - |
| `kuberina_ga` | - | `FEASIBLE` | 849 | 1,369 | 100 | 507.60 (99.14%) | 65.5395 | 90.59 | - |
| `cpsat_monolithic` | 1.0 | `UNKNOWN` | 0 | 2,218 | 0 | 0.00 (0.00%) | 1.4356 | 759.09 | - |
| `cpsat_monolithic` | 30.0 | `FEASIBLE` | 0 | 2,218 | 0 | 0.00 (0.00%) | 30.6147 | 6,560.46 | 102.1483 |
| `cpsat_monolithic` | 300.0 | `FEASIBLE` | 895 | 1,323 | 100 | 488.43 (95.40%) | 502.0931 | 7,340.40 | 17.4977 |
| `cpsat_pop` (`k=8`, `w=2`) | 1.0 | `UNKNOWN` | 0 | 2,218 | 0 | 0.00 (0.00%) | 1.1364 | 203.02 | - |
| `cpsat_pop` (`k=8`, `w=2`) | 30.0 | `FEASIBLE` | 906 | 1,312 | 100 | 497.83 (97.23%) | 23.0513 | 484.39 | - |
| `cpsat_pop` (`k=8`, `w=2`) | 300.0 | `FEASIBLE` | 900 | 1,318 | 100 | 505.59 (98.75%) | 225.5340 | 551.89 | - |

Earlier `sub100` `POP` ran with `sub_workers = 1` and placed only `141.24` GPUs (`27.59%`)
at `30 s`; keeping `min_sub_workers = 2` restored portfolio search (see §5.1).

### 4.3 Full MSC Irina (`620` nodes, `2,722` Pods, `4` gangs, `152.0` / `800` GPUs)

Every `FEASIBLE` blueprint passed `bin/kuberina check --no-color` with zero hard
constraint violations.

| Mode | Budget (s) | Status | Placed | Unplaced | Active nodes | Unmet affinity | Spread penalty | Wall (s) | Peak RSS (MiB) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `kuberina_phase1` | - | `FEASIBLE` | 2,722 | 0 | 540 | 1,011 | 15 | 0.1086 | 18.51 |
| `kuberina_ga` | - | `FEASIBLE` | 2,722 | 0 | 516 | 520 | 14 | 57.4359 | 257.45 |
| `cpsat_pop` (`k=16`, `w=2`) | 1.0 | `UNKNOWN` | 0 | 2,722 | 0 | - | - | 3.0243 | 280.51 |
| `cpsat_pop` (`k=16`, `w=2`) | 30.0 | `FEASIBLE` | 2,722 | 0 | 485 | 576 | 108 | 30.2635 | 750.36 |
| `cpsat_pop` (`k=16`, `w=2`) | 300.0 | `FEASIBLE` | 2,722 | 0 | 274 | 380 | 101 | 227.8117 | 880.43 |
| `cpsat_pop` (`k=32`, `w=2`) | 1.0 | `UNKNOWN` | 0 | 2,722 | 0 | - | - | 2.1291 | 175.30 |
| `cpsat_pop` (`k=32`, `w=2`) | 30.0 | `FEASIBLE` | 2,722 | 0 | 322 | 413 | 148 | 30.0729 | 353.84 |
| `cpsat_monolithic` probe | 30.0 (180s cap) | `UNKNOWN` | 0 | 2,722 | 0 | - | - | 97.66 | 6,925.17 |

**Key negative result for Kuberina:** On MSC Irina (low GPU utilization at `19%`),
`cpsat_pop` consolidated all `2,722` Pods onto fewer nodes (`274` at `k=16, 300s`; `322`
at `k=32, 30s`; `485` at `k=16, 30s`) and left fewer soft affinity rules unmet (`380`
and `413` at `k=16, 300s` and `k=32, 30s`) than `kuberina_ga` (`516` nodes, `520` unmet
affinity). Conversely, partitioning severely degraded `topologySpread`: total excess skew
rose from `14` (`kuberina_ga`) to `101` (`k=16, 300s`, max skew `24`), `108` (`k=16,
30s`, max skew `21`), and `148` (`k=32, 30s`, max skew `31`). The monolithic
probe built `1,526,316` variables and `1,929,189` constraints in `61.3509 s`, spent
`33.955 s` in CP-SAT with `0` branches, consumed `6,925.17 MiB` RSS, and returned
`UNKNOWN`.

### 4.4 Full Alibaba `seed 42` (`1,213` nodes, `6,212` GPUs, `10,866` Pods)

| Mode | Budget (s) | Status | Placed | Unplaced | Active nodes | GPU placed (`/ 6,212`) | Wall (s) | Peak RSS (MiB) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `kuberina_phase1` | - | `FEASIBLE` | 7,232 | 3,634 | 1,213 | 6,044.07 (97.30%) | 0.307 | 39.93 |
| `kuberina_ga` | - | `FEASIBLE` | 7,494 | 3,372 | 1,213 | 6,164.57 (99.24%) | 726.4795 | 426.79 |
| `cpsat_pop` (`k=32`, `w=2`) | 1.0 | `UNKNOWN` | 0 | 10,866 | 0 | 0.00 (0.00%) | 11.7257 | 669.64 |
| `cpsat_pop` (`k=32`, `w=2`) | 30.0 | `UNKNOWN` | 0 | 10,866 | 0 | 0.00 (0.00%) | 29.4085 | 965.90 |
| `cpsat_pop` (`k=32`, `w=2`) | 300.0 | `FEASIBLE` | 8,228 | 2,638 | 1,213 | 6,012.05 (96.78%) | 235.3109 | 2,268.10 |
| `cpsat_pop` (`k=16`, `w=2`) | 30.0 | `UNKNOWN` | 0 | 10,866 | 0 | 0.00 (0.00%) | 43.6741 | 2,312.89 |
| `cpsat_pop` (`k=16`, `w=2`) | 300.0 | `FEASIBLE` | 8,073 | 2,793 | 1,213 | 5,965.53 (96.03%) | 249.3893 | 6,591.77 |
| `cpsat_monolithic` probe | 30.0 (120s cap) | `TIMEOUT (124)` | 0 | 10,866 | 0 | 0.00 (0.00%) | 120.23 | 7,250.29 |

At `300 s` on full Alibaba (`seed 42`), `cpsat_pop` (`k=32`, `w=2`) placed more small Pods
(`8,228` vs `7,494`) than `kuberina_ga` yet allocated fewer GPUs: `6,012.05` (`96.78%`),
which is `32.02` GPUs below `kuberina_phase1` (`0.307 s`, `39.93 MiB`) and `152.52` GPUs
below `kuberina_ga` (`6,164.57`, `99.24%`, `426.79 MiB`). At `k=16, 300 s`, `cpsat_pop`
used `6,591.77 MiB` RSS and allocated `5,965.53` GPUs (`96.03%`). At `1 s` and `30 s`,
both `POP` configurations returned `UNKNOWN`. The monolithic scaling probe timed out at
`120.23 s` (`exit 124`) while consuming `7,250.29 MiB` RSS (`93%` of WSL RAM).

## 5. Limitations, defect caught, and remaining `B-4` items

### 5.1 Portfolio worker-count defect caught and fixed (`min_sub_workers = 2`)

The initial `POP` sweep at `c29f4b9` allocated `sub_workers = max(1, 8 // min(k, 8))`,
which set `num_search_workers = 1` whenever `k >= 8`. With `1` worker, OR-Tools CP-SAT
disables its multi-threaded portfolio primal heuristics and returned `0` Pods on all
`32/32` Alibaba sub-problems even at `56.28 s` each. On a controlled `part-0` probe
(`38` nodes, `340` Pods) at equal CPU-second budget:

- `w=1, t=56 s` (from `k=32, 300 s`): `UNKNOWN`, `0` Pods, `0.00` GPUs
- `w=2, t=28 s`: `FEASIBLE`, `261` Pods, `187.13` GPUs (`wall = 28.04 s`)
- `w=4, t=14 s`: `FEASIBLE`, `260` Pods, `180.52` GPUs (`wall = 14.07 s`)
- `w=8, t=7 s`: `UNKNOWN`, `0` Pods, `0.00` GPUs (`wall = 7.08 s`)

Setting `min_sub_workers = 2` (`4` parallel sub-problems × `2` workers on `8` threads)
restored fair portfolio search without exceeding the `8`-thread budget. Tables §4.2–§4.4
report the corrected `w=2` runs; the superseded `w=1` logs remain in
`docs/plans/benchmarks/b4-cpsat/` for auditability (`*_pop30*` / `*_pop300*` without
`_pop_v2`).

### 5.2 Other limitations and remaining items

- **`1,800 s` budget and `sa` optimizer:** This session stopped at `300 s` budgets and
  did not run `kuberina-engine`'s planned `--optimizer sa` mode. Those remain open in
  `BACKLOG.md` under `B-4` for a follow-up sweep on a machine with larger RAM if needed.
- **CP-SAT warm-start at `1 s`:** In an earlier `sub50_s42` check (`/tmp/b4-sub50-warm`),
  passing `--hint-blueprint` from `kuberina_phase1` still returned `UNKNOWN` at `1.0 s`
  because Python model construction and C++ presolve exceeded `1 s`.
- **Host RAM ceiling:** Results for `cpsat_monolithic` on `sub100` (`7.17 GiB`), MSC
  Irina (`6.76 GiB`), and full Alibaba (`7.08 GiB` at timeout) reflect a `7.6 GiB` WSL
  memory budget.
- **Note on `Spread penalty` sums:** Spread penalties in §4.3 are summed directly from
  `docs/plans/benchmarks/b4-cpsat/pop-v2-checks/*.txt` and
  `docs/plans/benchmarks/b4-cpsat/irina/checks/kuberina_*.txt` as
  `sum(max(0, actualSkew - maxSkew))`.
