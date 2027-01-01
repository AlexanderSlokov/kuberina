# Kuberina Backlog

This file contains specific tasks that an agent or contributor can execute.
[ROADMAP.md](ROADMAP.md) states *which capability Kuberina gets, and in which release*.
This file states *which files change, which prerequisites apply, and when each task is
complete*. When a task is complete, remove it from this file and write the result in
[CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.

The sections follow **execution and dependency order**, grouped by the artifact that each
stage changes:

1. **`v0.6.0` engine speed, constraint completeness, and memory safety (`S-1`, `K-2`,
   `B-2`, `M-1` to `M-3`, `K-1`):** Build on the `engine/` and `cli/internal/check`
   packages shipped in `v0.5.0`. Note that **`S-1` must complete before `B-2`**, because
   `S-1` checks for zero fitness regression against the current MSC Irina dataset before
   `B-2` adds Pod groups to that dataset.
1. **White paper updates (`docs/references/PAPER.md`):** **Always last. This sequence is a
   rule.** `PAPER.md` reports on the repository as it exists. Complete every code and
   documentation task of a milestone before updating `PAPER.md`.

---

## Stage 1 — `v0.6.0` engine speed, constraint completeness, and memory safety

Complete **`S-1` before `B-2`** so `S-1` verifies exact fitness parity on the current MSC
Irina dataset before `B-2` regenerates MSC Irina.

### 1B. Gang verification (`cli/` + `engine/` + `bench/`)

#### B-2 — Add Pod groups (gangs) to the MSC Irina benchmark

**Issue:** [#9](https://github.com/AlexanderSlokov/kuberina/issues/9) ·
**ROADMAP:** Phase 2 (`v0.6.0`) · **Depends on:** `S-1` (done)

IR v1 supports explicit `groups:` (`min_members`, `colocate`), but
`bench/gen_irina_testdata.py` generates zero Pod groups (`|G| = 0`). Thus, Gang Repair and
group Forward Checking are not exercised on MSC Irina.

**Changes:** `bench/gen_irina_testdata.py`, `engine/testdata/irina_*.yaml`,
`research/testdata/irina_*.yaml`, `engine/src/`, `cli/internal/check/`.
**Status: in progress** — `ResolveGroups` and `VerifyGangs` are drafted in
`cli/internal/check/{gangs,model,prepare,verify}.go`. `report.go` output,
`gangs_test.go`, `engine/` gang enforcement (`colocate`, `group.nodeSelector`, admission
`placed == 0` rule), `bench/gen_irina_testdata.py`, regenerated `irina_*.yaml`, and the
session record remain.
**Done when:**
- `bench/gen_irina_testdata.py` generates large multi-node GPU training gangs, medium
  co-located single-node gangs (`colocate: true`), and at least one unplaceable gang (when
  tested under admission) or tight all-or-nothing gang constraint.
- `kuberina check` (`cli/internal/check/`) verifies gang `min_members`, `colocate`, and
  group `nodeSelector` rules independently of `kuberina-engine`.
- A new session record documents the updated MSC Irina baseline fitness and runtime.

### 1C. Memory packing and usage divergence (`cli/` + `engine/`)

**Issues:** [#13](https://github.com/AlexanderSlokov/kuberina/issues/13),
[#28](https://github.com/AlexanderSlokov/kuberina/issues/28) (decided),
[#29](https://github.com/AlexanderSlokov/kuberina/issues/29) ·
**ROADMAP:** Phase 2 (`v0.6.0`), *Memory safety*

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| M-3 | Forward `--pack-memory-by` in `kuberina solve` and verify per-Pod packed memory and per-node memory-limit overcommit independently in `cli/internal/check` (`kuberina check`). Update `README.md` for `--pack-memory-by` and `--headroom`, and record the fixture and MSC Irina checks in `docs/references/sessions/` (closes [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). | `cli/internal/check/`, `cli/internal/solve/`, `cli/cmd/kuberina/`, `README.md`, `docs/references/sessions/` | M-2 (done) | `kuberina check` reports the exact same per-Pod packed memory and overcommitted nodes as `kuberina-engine` with zero shared code, `README.md` and `docs/references/ir-v1.md` document `limits`, `usage`, `--pack-memory-by`, and `--headroom`, and a session record documents the runs. |
| K-1 | Display per-node divergence between declared `requests` and recorded `usage` alongside the utilization heatmap in `kuberina check --html` ([#13](https://github.com/AlexanderSlokov/kuberina/issues/13), [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). | `cli/internal/check/` | M-3 | `kuberina check --html` displays per-node divergence between `requests` and `usage`, and an absent `usage` block leaves all outputs unchanged. |

### 1D. Offline combinatorial solver baselines (`bench/`)

**ROADMAP:** Phase 2 (`v0.6.0`), *Offline combinatorial solver baselines* ·
**Decision:** [ADR-0004](docs/explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| B-4 | Implement an open-source `Google OR-Tools CP-SAT` offline baseline runner in `bench/` supporting (1) symmetry-broken monolithic `CP-SAT` and (2) `POP + CP-SAT` (`k`-partitioned parallel solving, SOSP '21) on Kuberina IR v1 `infra.yaml` and `workloads.yaml`, writing standard `blueprint.yaml` files verified by `bin/kuberina check`. Run exact-oracle comparisons on 50–100-node Alibaba sub-clusters and equal-thread time-budgeted (`1 s`, `30 s`, `300 s`, `1,800 s`) comparisons against `kuberina-engine` (`none`, `sa`, `ga`) on full Alibaba and gang-enabled MSC Irina snapshots. | `bench/`, `Makefile`, `docs/references/sessions/`, `docs/plans/benchmarks/` | S-1, K-2, B-2 | Every `CP-SAT` and `POP + CP-SAT` blueprint passes `bin/kuberina check` with zero hard violations, unit tests verify symmetry-broken `gpuDevices` and partition merging on small fixtures, and a session record documents exact sub-cluster optimality gaps, presolve/RAM limits, and full-cluster anytime curves. |

---

## Stage 2 — White paper updates (`docs/references/PAPER.md`)

**Do each paper item only after its upstream repository tasks are complete.**

| ID | Task | Issue / Depends on | Done when |
|---|---|---|---|
| P-3 | Add the five-row evaluation comparison (`Online FGD` / `Best-Fit`, `Monolithic CP-SAT`, `POP + CP-SAT`, `Kuberina Phase 1`, `Kuberina SA / GA`) and updated `v0.6.0` session records to `docs/references/PAPER.md`, `docs/references/paper/main.tex`, and vector figures ([ADR-0004](docs/explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md)). | Depends on B-4 and `v0.6.0` engine tasks | `PAPER.md` and `PAPER.pdf` match all `v0.6.0` session records and pass `make paper-test`. |
