# Session record — Alibaba 130% overload capacity evaluation (seeds 42 and 43 to 51) — 2026-12-01

**Backlog item:** X-15 · **Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24)
**Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`, Stages 5b and 6, decision 20
**Kuberina commits:** `6775cc4` (seeds 42 to 44), `480d16b` (seeds 45 to 48 and 49 to 51); `solver/src` is identical to `006b1ab` across all ten runs.
**Instances:** Alibaba `openb_pod_list_default` tuned to 130% GPU demand on `openb_node_list_gpu_node` (1,213 GPU nodes, 6,212 GPUs; 10,766 to 10,866 Pods per seed). SHA-256 digests are in `docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/instances.sha256`.
**Host:** Linux 7.0.0-44-generic x86_64, 8 vCPU, 13 GiB RAM.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/`.

## What we measured

Decision 20 defines Experiment 2 as the 130% overload capacity evaluation on the Alibaba
GPU trace. Seed 42 is isolated as the calibration seed because Stages 1 to 5b inspected
it during development. Independent test statistics come strictly from seeds 43 to 51
(`n = 9`).

For each seed, we report three columns side by side:

1. **Published FGD online** — the GPU allocation ratio at 130% arrived demand from the
   upstream `experiments/analysis/expected_results/analysis_allo_discrete.csv` (calibrated
   to 0.00 difference on seed 42 in `2026-10-31-fgd-simulator-calibration.md`).
2. **Kuberina Phase 1 BFD** — `kuberina-solver plan ... --admission free --no-ga`
   (`overload_device_seed` in `solver/src/device_bfd.rs`, which does not read `arrival`).
3. **Kuberina Phase 1 + Phase 2 GA** — `kuberina-solver plan ... --admission free`
   (1,000-generation budget, population 1,024, capacity-safe mutations and crossover,
   without reading `arrival`).

Every blueprint (20 total across 10 seeds × 2 Kuberina configurations) was validated
independently by `inspector/inspector.py`. We also checked on seed 42 that removing
`arrival` from every declaration (`strip_arrival_fields`) gives a byte-identical
463,362-byte blueprint.

## Commands

From `bench/`, with `solver/target/release/kuberina-solver` built at `006b1ab`:

```shell
sha256sum -c ../docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/instances.sha256

../fgd-sim/.venv/bin/python -m alibaba.overload_eval \
  --ir-root alibaba/out \
  --discrete-csv ../fgd-sim/experiments/analysis/expected_results/analysis_allo_discrete.csv \
  --solver ../solver/target/release/kuberina-solver \
  --inspector ../inspector/inspector.py \
  --out ../docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload \
  --calibration-seed 42 \
  --test-seeds 43,44,45,46,47,48,49,50,51
```

## Summary statistics on independent test seeds 43 to 51 (`n = 9`)

Sample standard deviation uses `n - 1 = 8`. Seed 42 is excluded from all test statistics
and shown separately below.

| Column | Mode | Mean GPU allocation | Sample SD | Min | Max | Mean GPUs placed (of 6,212) | Mean wall clock |
|---|---|---|---|---|---|---|---|
| FGD | Online (Pod by Pod) | 95.40% | 0.08% | 95.27% | 95.49% | 5,926.4 | milliseconds / Pod (~2,164 s / 10,866 Pods in simulator) |
| Kuberina Phase 1 BFD | Offline snapshot (`--no-ga`) | 97.45% | 0.12% | 97.25% | 97.63% | 6,053.28 | 0.61 ± 0.24 s |
| Kuberina Phase 1 + GA | Offline snapshot (1,000 gens) | 99.28% | 0.04% | 99.21% | 99.32% | 6,167.50 | 1,992.09 ± 655.08 s (1,775.30 ± 83.25 s on the 8 uncontended seeds) |

## Per-seed results

| Seed | Split | Pods offered | FGD online (%) | Phase 1 BFD: GPUs (%) | Phase 1 Pods | Phase 1 wall | Phase 1 + GA: GPUs (%) | Phase 1 + GA Pods | Phase 1 + GA wall | Inspector violations |
|---|---|---|---|---|---|---|---|---|---|---|
| 42 | Calibration | 10,866 | 95.29% | 6,044.07 (97.30%) | 7,232 | 0.57 s | 6,164.57 (99.24%) | 7,494 | 1,759.40 s | 0 |
| 43 | Test | 10,793 | 95.32% | 6,054.08 (97.46%) | 7,185 | 0.52 s | 6,168.90 (99.31%) | 7,426 | 1,641.31 s | 0 |
| 44 | Test | 10,863 | 95.44% | 6,041.07 (97.25%) | 7,226 | 0.46 s | 6,162.90 (99.21%) | 7,484 | 1,752.14 s | 0 |
| 45 | Test | 10,813 | 95.48% | 6,056.40 (97.50%) | 7,203 | 0.50 s | 6,168.75 (99.30%) | 7,448 | 1,792.74 s | 0 |
| 46 | Test | 10,814 | 95.49% | 6,054.62 (97.47%) | 7,205 | 0.53 s | 6,168.49 (99.30%) | 7,442 | 1,733.94 s | 0 |
| 47 | Test | 10,831 | 95.27% | 6,041.79 (97.26%) | 7,212 | 0.48 s | 6,162.87 (99.21%) | 7,472 | 1,748.80 s | 0 |
| 48 | Test | 10,805 | 95.37% | 6,051.04 (97.41%) | 7,191 | 0.46 s | 6,169.03 (99.31%) | 7,425 | 1,754.79 s | 0 |
| 49 | Test | 10,835 | 95.47% | 6,058.56 (97.53%) | 7,215 | 0.46 s | 6,167.10 (99.28%) | 7,454 | 1,860.43 s | 0 |
| 50 | Test | 10,766 | 95.35% | 6,064.79 (97.63%) | 7,168 | 1.03 s | 6,169.42 (99.31%) | 7,395 | 3,726.38 s* | 0 |
| 51 | Test | 10,859 | 95.43% | 6,057.14 (97.51%) | 7,246 | 1.03 s | 6,170.02 (99.32%) | 7,484 | 1,918.25 s | 0 |

*\*Note on seed 50 wall clock:* During seed 50, a duplicate `overload_eval` worker ran
at the same time on the same 8 vCPU before it was stopped, roughly doubling the wall
clock (`3,726.38 s` vs `1,775.30 ± 83.25 s` across the 8 uncontended test seeds). An
earlier uncontended run of seed 50 reached the identical `6,169.42` GPUs (`99.31%`,
`7,395` Pods), confirming that `mutate_in_parallel` is deterministic across thread
scheduling.

Across all 20 blueprints, `inspector/inspector.py` reported 0 selector violations, `0.00`
capacity overflow on all eight dimensions, 0 GPU device violations, 0 affinity
violations, and 0 placement problems (`len(solution) + len(unplaced) == pods_offered`).

## Findings and trade-offs

- **X-15 holds, with zero calibration leakage.** Test seeds 43 to 51 (`97.45%` Phase 1,
  `99.28%` Phase 1 + GA) match and slightly exceed calibration seed 42 (`97.30%` and
  `99.24%`), confirming that the Stage 5b fixes generalize across unseen arrival samples.
- **Both solver phases contribute measurable capacity.** On seeds 43 to 51, Phase 1 BFD
  alone recovers `+2.05` percentage points (`+126.9` GPUs) above online FGD in `0.61 s` by
  seeing the whole snapshot and placing GPU Pods before CPU-only Pods. Phase 2 GA adds a
  further `+1.84` percentage points (`+114.2` GPUs, reaching `6,167.50 / 6,212` GPUs and
  leaving only `44.50` GPUs unused across 1,213 nodes) by trading CPU-blocking and
  ill-fitting Pods and pairing fractional `gpuMilli` shares.
- **Meaning of the comparison.** Kuberina sees all ~10,800 Pods before it selects and
  places a subset (`--admission free`), whereas FGD schedules one Pod at a time without
  relocating earlier Pods. The `+3.88` percentage point difference (`+241.1` GPUs)
  measures the hardware capacity recovered by pre-deployment batch planning over online
  scheduling, not a replacement for an online scheduler.
- **Where Kuberina is worse — wall-clock cost and convergence.** Phase 2 GA ran all 1,000
  generations without hitting early stop on every seed (`~29.6` minutes per seed on 8
  vCPU), because small swaps continued to improve fitness past `0.01%` every 200
  generations. Under strict arrival-order prefixes without cherry-picking
  (`2026-11-28-e1-cross-check-ga.md`), FGD also reached its first rejection later than
  from-scratch GA (`7,885` vs `7,537..7,666` on seed 42). Kuberina therefore complements
  runtime schedulers at pre-deployment time and cannot replace `kube-scheduler` for live
  Pod-by-Pod arrivals.
