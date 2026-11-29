# TODO

This page tells the Founder and the next agent what to do next on the branch
`24-challenge-alibaba`. The branch is for
[issue #24](https://github.com/AlexanderSlokov/kuberina/issues/24).

> [!IMPORTANT]
> On 2026-11-29, the Founder set two experiments for #24:
> 1. **Experiment 1 (Node Consolidation):** At 60%, 70%, 80%, and 90% GPU demand,
>    Kuberina plans the full snapshot with zero unplaced Pods (`unplaced = 0`, matching
>    `kuberina-forge out`). Compare active nodes and stranded GPU against FGD, Best-Fit,
>    and Random on seeds 42 to 45.
> 2. **Experiment 2 (130% Overload Ceiling):** Isolate seed 42 as the calibration seed.
>    Report independent results on seeds 43 to 51 across three columns: FGD online,
>    Kuberina Phase 1 offline BFD, and Kuberina Phase 1 + Phase 2 GA without reading
>    `arrival`.

To use this page, find your section. Start at its first item. When an item is complete,
remove it. When `BACKLOG.md` contains an item, remove it from this page. Updated
2026-11-29.

The [plan for #24](docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md) is the plan of
record. Its *Progress* table shows the status of each stage. Its section 8 lists the
decisions of the Founder. `BACKLOG.md` gives the files and the "done when" condition of
each task.

## Terms

This table gives the terms that this page uses:

| Term | Meaning |
|---|---|
| _Consolidation snapshot_ | A Pod prefix at 60%, 70%, 80%, or 90% of cluster GPU capacity. Every Pod fits (`unplaced = 0`). |
| _Overload snapshot_ | The full set of Pods of one seed, at 130% of the GPU capacity. |
| _Free admission_ | The solver can select any set of Pods to place (`--admission free`). It does not read `arrival`. |
| _Device-aware BFD_ | Phase 1 placement on clusters with `gpuDevices`: GPU Pods before CPU-only Pods, consolidating onto active and large nodes first. |
| _Genetic algorithm (GA)_ | Phase 2 search of the solver. It starts from the Phase 1 placement. |
| _Fragmentation Gradient Descent (FGD)_ | The online scheduling policy that Alibaba published with the trace. |
| _MSC Irina_ | The synthetic regression cluster of Kuberina (620 nodes, 2,714 Pods). |

## For the Founder

These tasks belong to the Founder. Agents prepare material for them. Agents do not make
these decisions.

1. **Discuss and complete
   [RFC-0001](docs/explanation/rfc/0001-chia-tang-va-lo-trinh-thay-doi.md).**
1. **Decide on [#28](https://github.com/AlexanderSlokov/kuberina/issues/28).** It blocks
   [#29](https://github.com/AlexanderSlokov/kuberina/issues/29) (`--pack-memory-by`) and
   [#30](https://github.com/AlexanderSlokov/kuberina/issues/30) (`kuberina-manifest`).
1. **Decide on three sets of derived files:**
    - `docs/references/PAPER.pdf` is from 2026-07-26. `PAPER.md` changed after that date.
    - `research/testdata/irina_*.yaml` from `make research-generate-testdata`.
    - Six small `*.out` files in `docs/plans/benchmarks/alibaba-gpu-v2023/x1-seed42/`.

## For the current agent

Complete backlog items X-11 to X-15 in `BACKLOG.md`:

1. **X-11:** Build and verify the Go snapshot generator against all 43,335 arrivals of
   seeds 42 to 45. Generate the IR snapshots for seeds 42 to 51 without running more
   simulator scheduling cells.
1. **X-12:** Remove the `arrival` shortcut from `--admission free`, pack GPU Pods before
   CPU-only Pods with consolidating device-aware BFD, and let the trade move evict
   CPU-only Pods on GPU nodes.
1. **X-13:** Align unplaced weights with GPU capacity on GPU-device clusters and keep
   crossover within capacity.
1. **X-14:** Run Experiment 1 (60%, 70%, 80%, and 90% consolidation on seeds 42 to 45),
   validate every blueprint with the inspector, and write the session record.
1. **X-15:** Run Experiment 2 (130% overload on independent seeds 43 to 51, seed 42
   isolated as calibration), validate every blueprint with the inspector, and write the
   session record.

## Later, outside #24

Do these tasks after #24 is complete:

- **S-1:** Open a GitHub issue. Change affinity targets and spread groups to indices one
  time at load.
- **K-2:** Make topology spread read `topology.kubernetes.io/zone`.
- **P-1:** Correct section 7 of the paper with the MSC Irina results of `096177e`. Then
  close [issue #26](https://github.com/AlexanderSlokov/kuberina/issues/26).
- **Research parser:** Update `research/src/kuberina/parser.py` for `gpuDevices`,
  `gpuMilli`, and `arrival`, or state its scope in `docs/references/ir-v1.md`.
- **User documentation:** Write how-to guides for shared GPUs and admission in
  `docs/how-to/`.

## Before you continue

### Run the tests

Go is at `$HOME/sdk/go1.26.1/bin`. To run all tests, run `forge-test`, `solver-test`,
`inspector-test`, and `bench-test`. Run `black` only on the Python files that you
changed.

### Check the solver for regressions

MSC Irina is the regression check for each solver change. Run the solver without
`--admission`. The FFD seed fitness must be 1,587,653.1260 for full packing and
2,311,466.1293 with `--headroom 20`.

## Completed

| Item | Result | Commit | Record |
|---|---|---|---|
| X-1 | The FGD simulator gives the published seed-42 figures | `0e30c94` | `2026-10-31-fgd-simulator-calibration.md` |
| K-3 | Affinity rules go to the solver. The inspector checks them. MSC Irina uses IR v1. | `096177e` | `2026-11-01-irina-with-affinity.md` |
| X-2 | The trace adapter `bench/alibaba/` writes seed 42 as IR: 1,213 nodes, 10,866 Pods, 8,075,080 milli-GPU | `df5895e` | `2026-11-01-alibaba-trace-adapter.md` |
| X-3 | `gpuDevices` and `gpuMilli` check the GPUs one device at a time | `e6acca3` | `2026-11-01-per-device-gpu.md` |
| X-4 | `arrival`, `unplaced:`, and `--admission in-order` or `free` | `cfee303` | `2026-11-01-admission.md` |
| S-2 | Fragmentation and the walk count stranded GPU. `--no-ga` exists. | `112be75` | `2026-11-03-objective-weights.md` |
| X-5 | Scale check at `e5f520f` | `e5f520f` | `2026-11-03-alibaba-scale-check.md` |
| GA probe | Blind GA moves breach capacity on a full cluster | `99a4b8a` | `2026-11-06-free-ga-moves.md` |
| X-8, X-9 | GA mutation stays in capacity. `--no-repair` gives 7,653 and 92.30% on seed 42. | `7da3068` | `2026-11-08-ga-moves-within-capacity.md` |
| X-10 | Historical run of free admission from the walk on seed 42 (superseded on 2026-11-29) | `a342ec4` | `2026-11-27-free-admission-from-walk.md` |
| X-7 | In arrival sequence, the GA boundary is between 7,537 and 7,666 Pods. The Founder kept the GA (ADR-0003). | `a0028f0` | `2026-11-28-e1-cross-check-ga.md` |
