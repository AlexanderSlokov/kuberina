# Session record — Alibaba pre-deployment node consolidation (60% to 90% load) — 2026-11-29

**Backlog item:** X-14 · **Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24)
**Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`, Stages 5b and 6, decision 20
**Kuberina commit:** `f4a8a88` (`solver/src` identical to `006b1ab`).
**Instances:** Alibaba `openb_pod_list_default` on `openb_node_list_gpu_node` (1,213 GPU nodes, 6,212 GPUs), arrival prefixes at 60%, 70%, 80%, and 90% of cluster GPU capacity on seeds 42, 43, 44, and 45, with `arrival` omitted from every workload file.
**Host:** Linux 7.0.0-44-generic x86_64, 8 vCPU, 13 GiB RAM.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/exp1-consolidation/`.

## What we measured

Decision 20 defines Experiment 1 as pre-deployment node consolidation at feasible cluster
loads (60%, 70%, 80%, and 90% of the 6,212 GPUs). At these loads, Kuberina plans without
`--admission`: 100% of the offered Pods must fit (`unplaced = 0`), which matches the
contract of `kuberina-forge out`. Each prefix workload file omits the `arrival` field so
that the solver receives a pure pre-deployment manifest.

We compared Kuberina Phase 1 (`--no-ga`, consolidating device-aware BFD in
`solver/src/device_bfd.rs`) against the logged online placements of the Alibaba simulator
on the exact same Pod prefixes: `06-FGD` and `05-BestFit` on seeds 42 to 45, and
`01-Random` on seeds 42 to 44 (seed 45 has no `01-Random` simulator log on disk). Every
Kuberina blueprint was checked independently by `inspector/inspector.py`.

## Commands

From `bench/`, with `solver/target/release/kuberina-solver` built at `006b1ab`:

```shell
for s in 42 43 44 45; do
  ../fgd-sim/.venv/bin/python -m alibaba.consolidation_eval \
    --infra alibaba/out/seed$s/infra.yaml \
    --sequence alibaba/out/seed$s/sequence.csv \
    --pods alibaba/data/openb_pod_list_default.csv \
    --solver ../solver/target/release/kuberina-solver \
    --inspector ../inspector/inspector.py \
    --out ../docs/plans/benchmarks/alibaba-gpu-v2023/exp1-consolidation/seed$s
done
```

## Mean results across seeds 42 to 45

Cluster inventory: 1,213 GPU servers and 6,212 GPUs. `Random` averages cover seeds 42 to
44 (`n = 3`); all other columns cover seeds 42 to 45 (`n = 4`).

| Load | Metric | FGD (online) | Best-Fit (online) | Random (online, `n = 3`) | Kuberina Phase 1 (offline) | Kuberina vs FGD |
|---|---|---|---|---|---|---|
| 60% | Pods rejected | 0 | 0 | 3.00 (9 total) | 0 | 0 |
| 60% | Active nodes | 776.50 ± 6.76 | 943.00 ± 1.41 | 1,209.00 ± 2.00 | 548.00 ± 2.16 | −228.50 nodes (−29.4%) |
| 60% | Stranded GPU | 174.82 | 225.07 | 459.34 | 181.32 | +6.50 GPUs (worse) |
| 70% | Pods rejected | 0 | 0 | 7.33 (22 total) | 0 | 0 |
| 70% | Active nodes | 902.75 ± 8.69 | 1,025.75 ± 1.26 | 1,212.00 ± 0.00 | 665.75 ± 5.12 | −237.00 nodes (−26.3%) |
| 70% | Stranded GPU | 201.12 | 259.37 | 491.62 | 278.37 | +77.25 GPUs (worse) |
| 80% | Pods rejected | 0 | 0 | 13.67 (41 total) | 0 | 0 |
| 80% | Active nodes | 1,028.50 ± 2.52 | 1,108.00 ± 0.82 | 1,213.00 ± 0.00 | 758.25 ± 3.86 | −270.25 nodes (−26.3%) |
| 80% | Stranded GPU | 230.06 | 296.06 | 509.74 | 283.06 | +53.00 GPUs (worse) |
| 90% | Pods rejected | 0 | 0 | 190.00 (570 total) | 0 | 0 |
| 90% | Active nodes | 1,155.75 ± 4.03 | 1,190.25 ± 0.50 | 1,213.00 ± 0.00 | 1,041.25 ± 0.96 | −114.50 nodes (−9.9%) |
| 90% | Stranded GPU | 259.30 | 330.05 | 498.15 | 233.30 | −26.00 GPUs (better) |

## Per-seed results and cost

| Seed | Load | Pods | GPU placed | Active nodes: FGD / Best-Fit / Random / Kuberina | Stranded GPU: FGD / Best-Fit / Kuberina | Kuberina wall clock | Inspector violations |
|---|---|---|---|---|---|---|---|
| 42 | 60% | 5,021 | 3,726.75 | 780 / 944 / 1,211 (2 rej.) / 551 | 182.25 / 225.25 / 198.25 | 32.99 s | 0 |
| 42 | 70% | 5,857 | 4,345.81 | 904 / 1,026 / 1,212 (6 rej.) / 671 | 205.19 / 259.19 / 241.19 | 51.03 s | 0 |
| 42 | 80% | 6,678 | 4,969.15 | 1,032 / 1,108 / 1,213 (12 rej.) / 762 | 231.85 / 295.85 / 287.85 | 49.98 s | 0 |
| 42 | 90% | 7,493 | 5,589.85 | 1,159 / 1,190 / 1,213 (211 rej.) / 1,041 | 258.15 / 327.15 / 232.15 | 59.90 s | 0 |
| 43 | 60% | 4,935 | 3,726.83 | 773 / 941 / 1,207 (6 rej.) / 546 | 173.17 / 216.17 / 172.17 | 30.65 s | 0 |
| 43 | 70% | 5,779 | 4,348.14 | 891 / 1,024 / 1,212 (11 rej.) / 669 | 198.86 / 250.86 / 295.86 | 44.33 s | 0 |
| 43 | 80% | 6,609 | 4,969.47 | 1,026 / 1,107 / 1,213 (16 rej.) / 758 | 231.53 / 287.53 / 284.53 | 54.08 s | 0 |
| 43 | 90% | 7,485 | 5,589.99 | 1,158 / 1,190 / 1,213 (166 rej.) / 1,042 | 263.01 / 325.01 / 234.01 | 57.02 s | 0 |
| 44 | 60% | 4,945 | 3,726.41 | 784 / 944 / 1,209 (1 rej.) / 548 | 174.59 / 234.59 / 179.59 | 30.91 s | 0 |
| 44 | 70% | 5,774 | 4,348.20 | 912 / 1,027 / 1,212 (5 rej.) / 660 | 201.80 / 267.80 / 284.80 | 45.41 s | 0 |
| 44 | 80% | 6,588 | 4,969.15 | 1,028 / 1,109 / 1,213 (13 rej.) / 753 | 229.85 / 304.85 / 266.85 | 47.82 s | 0 |
| 44 | 90% | 7,468 | 5,590.44 | 1,156 / 1,191 / 1,213 (193 rej.) / 1,042 | 259.56 / 337.56 / 235.56 | 57.37 s | 0 |
| 45 | 60% | 4,956 | 3,726.73 | 769 / 943 / — / 547 | 169.27 / 224.27 / 175.27 | 31.15 s | 0 |
| 45 | 70% | 5,832 | 4,348.39 | 904 / 1,026 / — / 663 | 198.61 / 259.61 / 291.61 | 46.84 s | 0 |
| 45 | 80% | 6,665 | 4,963.98 | 1,028 / 1,108 / — / 760 | 227.02 / 296.02 / 293.02 | 51.48 s | 0 |
| 45 | 90% | 7,498 | 5,590.51 | 1,150 / 1,190 / — / 1,040 | 256.49 / 330.49 / 231.49 | 57.80 s | 0 |

In every one of the 16 runs, `inspector/inspector.py` reported 0 selector violations,
`0.00` capacity overflow on all eight dimensions, 0 GPU device violations, 0 unassigned
Pods, 0 affinity violations, and 0 placement problems.

## Findings and trade-offs

- **X-14 holds.** Kuberina placed 100% of the Pods (`unplaced = 0`, exit status `0`,
  `metadata.feasible = true`) on all 16 prefix snapshots without `arrival`.
- **Node consolidation saves 114.5 to 270.3 GPU servers against FGD.** When it sees the
  full deployment snapshot in advance, Kuberina keeps 665.0 servers completely empty at
  60% load, 547.3 at 70%, 454.8 at 80%, and 171.8 at 90%. Online FGD spreads Pods across
  228.5 to 270.3 more servers at 60% to 80% load and 114.5 more servers at 90% load.
- **Where Kuberina is worse — stranded GPU at 60% to 80% load.** At 60%, 70%, and 80%
  load, Kuberina leaves 6.50, 77.25, and 53.00 more stranded GPUs on partially used
  devices than FGD. This happens because `consolidating_device_seed` restricts placement
  to the smallest feasible prefix of high-capacity nodes (`548` to `758` nodes instead of
  `777` to `1,029`), trading per-device slack inside active nodes for whole-node
  evacuation. At 90% load, where most 8-GPU and 4-GPU nodes are active, Kuberina uses
  114.5 fewer nodes than FGD *and* leaves 26.00 fewer stranded GPUs (`233.30` vs
  `259.30`).
- **Where Kuberina is worse — wall-clock cost.** Kuberina Phase 1 binary search took
  31.42 s at 60% load, 46.91 s at 70%, 50.84 s at 80%, and 58.02 s at 90% (`11` binary
  search probes per solve). That cost is acceptable for pre-deployment capacity planning
  and incompatible with online Pod-by-Pod scheduling.
