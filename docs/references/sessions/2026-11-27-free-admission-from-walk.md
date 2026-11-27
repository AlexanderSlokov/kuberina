# Session record — Free admission from the walk on seed 42 — 2026-11-27

**Backlog item:** X-10 · **Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24)
**Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`, Stage 5a, decision 14
**Kuberina commit:** `d7521ee`, whose `solver/src` is identical to `7da3068`.
**Instance:** seed 42, tuned default set, 1,213 nodes and 10,866 Pods. `infra.yaml`
SHA-256 `4019a82bf3f07cf552b3092f138736791bfebacb43cce77ead193f78a279ac0a`,
`workloads.yaml` SHA-256
`ea5df9ae4e4d95147991b9f3137ba47fcc8120984c3368c5252b39b9b3b598f4`, as in
`2026-11-03-alibaba-scale-check.md`.
**Host:** Linux 7.0.0-44-generic x86_64, 8 vCPU, 13 GiB RAM.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/x10-seed42/`.

## What was measured

Decision 14 starts free admission from the in-order walk. This session ran one
free-admission solve on seed 42 and checked its blueprint with the inspector. The X-10
condition is that the final fitness is at or below the walk's fitness and that the
inspector reports no violation.

## Commands

From the repository root, with the solver built by `cargo build --release` in
`solver/`:

```shell
taskset -c 4-7 kuberina-solver plan --infra bench/alibaba/out/seed42/infra.yaml \
    --workloads bench/alibaba/out/seed42/workloads.yaml --admission free
taskset -c 0-3 uv run --with pyyaml python inspector/inspector.py \
    --infra bench/alibaba/out/seed42/infra.yaml \
    --workloads bench/alibaba/out/seed42/workloads.yaml \
    --solution kuberina_solution.yaml --output dashboard.html
```

Wall clock and peak memory come from `/usr/bin/time -f "%e s, %M KB"`. The solver was
pinned to 4 of the 8 vCPU. During the whole solve, two FGD simulator cells for seed 43
ran on the other 4 vCPU (`x6-simulator/`). The GA's result does not depend on the thread
count, because each parallel mutation draws from a stream seeded by the main generator
(`solver/src/phase2_ga.rs`, `mutate_in_parallel`). The wall clock does, so it is not
comparable with the 8-vCPU runs of earlier records.

## Results

The following table compares the solve with the free-admission solve from FFD at
`e5f520f` (`2026-11-03-alibaba-scale-check.md`) and with the in-order solve at
`7da3068` (`2026-11-08-ga-moves-within-capacity.md`):

| Quantity | `free` from FFD, `e5f520f`, 8 vCPU | `in-order`, `7da3068`, 8 vCPU | `free` from the walk, `d7521ee`, 4 vCPU |
|---|---|---|---|
| Wall clock | 1,313.81 s | 244.44 s | 2,102.45 s |
| Peak memory | 439,656 KB | 548,836 KB | 540,480 KB |
| Phase 1 | 0.09 s (FFD) | 15.05 s (walk) | 16.71 s (walk) |
| Phase 2 (GA) | 1,313.53 s, no early stop | 229.13 s, stopped at generation 200 | 2,085.49 s, 1,000 of 1,000 generations, no early stop |
| Seed fitness | 117,862,657.8318 | 109,285,356.4890 | 109,285,356.4890 |
| Final fitness | 116,521,226.9378 | 109,041,102.5884 | 103,577,300.4708 |
| Pods placed, unplaced | 6,799, 4,067 | 8,318, 2,548 | 8,405, 2,461 |
| GPU allocation | 5,780.49 of 6,212 GPUs (93.05%) | 5,865.21 (94.42%) | 5,978.16 (96.24%) |
| `metadata.feasible`, exit status | true, 0 | true, 0 | true, 0 |
| Inspector violations | not run | 0 | 0 |

The inspector reported zero violations of every kind: no capacity overflow on any
dimension, no selector, GPU device, affinity, or placement violation, and no unassigned
Pod. It took 20.46 s and 141,768 KB.

The GA's best fitness fell at each logged point, from 109,225,712.8272 at generation 0
to 103,595,562.7578 at generation 990. It did not converge within the 1,000-generation
budget.

Compared with the in-order blueprint at `7da3068`, the free blueprint leaves out 222
Pods that the in-order blueprint placed, and places 309 Pods that it left out. The first
Pod left out is at arrival index 59. Under free admission, arrival order does not bind,
so that index carries no E1 meaning.

## Findings

- **X-10 holds.** The final fitness, 103,577,300.4708, is 5.22% below the walk's
  109,285,356.4890, and the inspector reports no violation. IR v1 §3.5 already states
  what `arrival` does under free admission.
- **Free admission now ends ahead of in-order admission on seed 42.** It places 87 more
  Pods and 112.95 more GPUs than the in-order solve: 96.24% against 94.42%. From FFD at
  `e5f520f`, free admission ended behind the walk at 93.05%. The comparison is offline
  against in-order: free admission chooses its Pods after seeing all of them.
- **The GA had more to gain.** It improved through all 1,000 generations. A longer
  budget may give a better result. This session did not test one, because the GA
  settings stay fixed for the experiments (decision 12).
- **The E3 cost per seed is 2,102 s on 4 vCPU.** The plan budget gave 1,314 s from the
  FFD start on 8 vCPU. Ten seeds at the measured rate take about 5.8 hours on 4 vCPU.

## Not done in this session

- The other nine seeds of E3, which X-6 runs.
- A repeat of this solve on 8 vCPU with no other load.
