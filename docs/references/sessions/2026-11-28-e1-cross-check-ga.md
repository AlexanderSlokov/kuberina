# Session record — E1 cross-check with the GA and the ADR-0003 outcome — 2026-11-28

**Backlog items:** X-7, X-6 · **Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24)
**Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`, Stages 6 and 6a
**Kuberina commit:** `a0028f0`, whose `solver/src` is identical to `7da3068`.
**Instance:** seed 42, as in `2026-11-27-free-admission-from-walk.md`.
**Simulator:** as in `2026-11-27-e1-cross-check-phase1.md`.
**Host:** Linux 7.0.0-44-generic x86_64, 8 vCPU, 13 GiB RAM.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/x7-seed42-ga/` and
`docs/plans/benchmarks/alibaba-gpu-v2023/x6-simulator/`.

> [!NOTE]
> After this session, the plan dropped every arrival-order experiment (plan, decision 15),
> because Kuberina plans a whole snapshot in one run. The figures below stand as measured.
> The Founder then kept the GA (ADR-0003, amendment of 2026-11-28).

## What was measured

This session ran the X-7 binary search again, with the command of
`2026-11-27-e1-cross-check-phase1.md`, at 20:00:55 local time. The search solves each
probe by Phase 1 alone (`--no-ga`) and then by Phase 1 followed by the genetic algorithm
(GA). It was stopped at 22:31, during its seventh GA probe, at 7,602 Pods. The verdict
of ADR-0003 needs the GA boundary only against the walk's first rejection, and the
probes that finished settle that comparison.

Beside the search, the simulator ran 6 of the 25 cells left for seeds 43 to 51. The two
cells that were running at 22:28, Random on seed 45 and FGD on seed 46, were stopped,
and their output was deleted.

## Results

### Phase 1 alone, repeated

The 13 probes of the Phase 1 search gave the same verdict and the same seed fitness as
on 2026-11-27. FFD places the first 7,245 Pods in full and fails the first 7,246.

### Phase 1 with the GA

The following table lists the probes of the GA search in the order the search made
them. A verdict is the solver's: exit status 0 with `FEASIBLE`, or 1 with `INFEASIBLE`.
The overflow column gives the capacity that the infeasible blueprint exceeds:

| Prefix length | Phase 1 verdict | GA verdict | Seed fitness | Final fitness | Overflow | GA generations | Wall clock |
|---|---|---|---|---|---|---|---|
| 4,158 | feasible | feasible | 142,641.8654 | 142,361.8363 | — | 404, converged | 389.40 s |
| 6,237 | feasible | feasible | 219,556.5858 | 217,171.5330 | — | 1,000 | 1,464.46 s |
| 7,277 | infeasible | feasible | 19,600,071.9384 | 261,363.4894 | — | 1,000 | 1,750.53 s |
| 7,797 | infeasible | infeasible | 256,272,118.3180 | 1,566,205.4045 | 31.98 GPU, 0.01 CPU | 1,000 | 1,778.37 s |
| 7,537 | infeasible | feasible | 120,796,489.5808 | 254,614.7708 | — | 1,000 | 1,773.55 s |
| 7,667 | infeasible | infeasible | 185,941,577.1950 | 1,259,170.7920 | 0.67 GPU | 1,000 | 1,778.64 s |
| 7,602 | infeasible | stopped | 153,969,339.6022 | — | — | — | — |

The probe at 4,158 Pods repeats the run of 2026-11-27: the same final fitness and the
same early stop at generation 404. Its wall clock was 389.40 s, against 397.33 s. The six
finished GA probes took 8,934.95 s in total. No probed pair breaks monotonicity.

### Simulator cells

The following table lists the cells that finished in this session:

| Seed | Policy | Wall clock | Peak memory | Exit status |
|---|---|---|---|---|
| 43 | 01-Random | 2,837.14 s | 3,352,084 KB | 0 |
| 44 | 06-FGD | 2,710.33 s | 2,908,828 KB | 0 |
| 44 | 05-BestFit | 2,738.13 s | 2,543,464 KB | 0 |
| 44 | 01-Random | 2,953.98 s | 3,406,148 KB | 0 |
| 45 | 06-FGD | 2,836.57 s | 3,004,172 KB | 0 |
| 45 | 05-BestFit | 2,770.40 s | 2,566,332 KB | 0 |

Eight of the 27 cells are done. `x6-simulator/cells_remaining.sh` holds the other 19,
starting with Random on seed 45.

## Findings

- **The GA loses under ADR-0003.** With the GA, the longest prefix placed in full lies
  between 7,537 Pods (feasible) and 7,666 Pods (7,667 is infeasible). The walk with
  repair first rejects at arrival index 7,775, so it places the first 7,775 Pods
  (`2026-11-08-ga-moves-within-capacity.md`). The walk's first rejection comes after the
  GA boundary, by 109 to 238 Pods, so the condition for removal in ADR-0003 holds. The
  question of a tie does not arise.
- **The GA adds Pods over FFD alone.** It makes two FFD-infeasible prefixes feasible,
  7,277 and 7,537 Pods, and moves the boundary from 7,245 Pods to at least 7,537, a gain of 292 to 421 Pods.
- **The walk costs a fraction of one GA probe.** The walk with repair took 16.71 s on
  the whole instance, as Phase 1 of the free-admission solve
  (`2026-11-27-free-admission-from-walk.md`).
  One GA probe near the boundary takes about 1,775 s on 4 vCPU.
- **The probe at 7,667 Pods came close.** Its blueprint exceeds GPU capacity by 0.67 GPU,
  and the GA ran its full 1,000 generations without converging. A longer budget may make
  it feasible. The GA settings stay fixed for the experiments (decision 12), so this
  session did not test one.
- **The boundary against the walk without repair is open.** The walk without repair first
  rejects at 7,653, inside the interval from 7,537 to 7,666.
- **The first time estimate was low.** The plan of 2026-11-27 took 400 s per GA probe from
  the probe at 4,158 Pods. Probes from 6,237 Pods upward ran the full budget and took
  1,464 s to 1,779 s.

## Not done in this session

- The exact GA boundary: probes at 7,602 Pods and below were not finished.
- The other 19 simulator cells, and X-6 over seeds 42 to 51.
- The removal steps of ADR-0003 as ROADMAP items: deprecate, sunset, and remove.
