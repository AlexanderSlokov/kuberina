# Kuberina Backlog

This file contains specific tasks that an agent or contributor can execute.
[ROADMAP.md](ROADMAP.md) states *which capability Kuberina gets, and in which release*.
This file states *which files change, which prerequisites apply, and when each task is
complete*. When a task is complete, remove it from this file and write the result in
[CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.

The sections follow **execution and dependency order**, grouped by the artifact that each
stage changes:

1. **`v0.6.0` offline combinatorial solver baselines (`B-4`):** Build on the completed
   `v0.6.0` engine speed, constraint completeness, and memory safety work (`S-1`, `K-2`,
   `B-2`, `M-1` to `M-3`, `K-1`) and the `engine/` and `cli/internal/check` packages
   shipped in `v0.5.0`.
1. **White paper updates (`docs/references/PAPER.md`):** **Always last. This sequence is a
   rule.** `PAPER.md` reports on the repository as it exists. Complete every code and
   documentation task of a milestone before updating `PAPER.md`.

---

## Stage 1 — `v0.6.0` engine speed, constraint completeness, and memory safety

`S-1`, `K-2`, `B-2`, `M-1` to `M-3`, and `K-1` are complete. The remaining Stage 1 task is
`B-4` on the gang-enabled MSC Irina and Alibaba snapshots.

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
