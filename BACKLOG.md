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

### 1A. Engine fitness performance (`engine/src/`)

**ROADMAP:** Phase 2 (`v0.6.0`), *Search speed and quality* ·
**Evidence:** `docs/references/sessions/2026-11-01-irina-with-affinity.md`

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| S-1 | Convert affinity targets and topology spread groups to integer indices once at load time, and evaluate only the delta that a mutation changes. (**Run before `B-2`.**) **Status: in progress** — pre-`S-1` baseline logs captured in `docs/plans/benchmarks/s1-indexed-fitness/` (`before_fitness_timing.txt`: `6.329 ms/call`; `before_irina_full_no_ga.txt`: `1587653.1260`; `before_irina_h20_no_ga.txt`: `2311466.1293`; `before_irina_full_ga.txt`: `1411270.6189`). Capture `before_irina_h20_ga.txt`, implement indexed and delta fitness in `engine/src/`, verify parity and `< 1 ms`, and write the session record. | `engine/src/model.rs`, `engine/src/target_resolution.rs`, `engine/src/fitness.rs` | — | MSC Irina seed fitness and final fitness match commit `7da3068` to the last digit in both full-packing and `--headroom 20` modes, and one call of `compute_fitness` takes less than `1 ms` on the FFD seed (down from `12.3 ms`). Recorded in `docs/references/sessions/`. |

### 1B. Topology spread and gang verification (`cli/` + `engine/` + `bench/`)

#### K-2 — Support standard Kubernetes topology keys in `topologySpread`

**ROADMAP:** Phase 2 (`v0.6.0`) · **Depends on:** — ·
**Found:** 2026-10-31 at commit `c15a04c`

`kuberina convert` copies `topologyKey` verbatim (for example,
`topology.kubernetes.io/zone`), while `compute_topology_spread_penalty` in
`engine/src/fitness.rs` recognizes only `"zone"` and `"rack"` and scores `0.00` on all
other keys. On `cli/testdata/manifests`, both `trainer` replicas land in `az-2` while
eligible `az-1` stays empty (`maxSkew: 1`, actual skew `2`, reported penalty `0.00`).

**Changes:** `docs/references/ir-v1.md` §3, `cli/internal/` or `engine/src/fitness.rs`,
`cli/internal/check/`.
**Status: partial** — `docs/references/ir-v1.md` §3.1.2 and `cli/internal/check/` (`spread.go`, `spread_test.go`) are complete. `kuberina-engine` support and its regression test on `cli/testdata/manifests` remain.
**Done when:**
- [x] `docs/references/ir-v1.md` lists the accepted `topologyKey` values and how they map to
  node fields or labels.
- [ ] `kuberina-engine` scores `topology.kubernetes.io/zone` and `kubernetes.io/hostname`
  correctly, with a regression test on `cli/testdata/manifests`.
- [x] `kuberina check` reports the actual skew of each `topologySpread` group.

#### B-2 — Add Pod groups (gangs) to the MSC Irina benchmark

**Issue:** [#9](https://github.com/AlexanderSlokov/kuberina/issues/9) ·
**ROADMAP:** Phase 2 (`v0.6.0`) · **Depends on:** **S-1**

IR v1 supports explicit `groups:` (`min_members`, `colocate`), but
`bench/gen_irina_testdata.py` generates zero Pod groups (`|G| = 0`). Thus, Gang Repair and
group Forward Checking are not exercised on MSC Irina.

**Changes:** `bench/gen_irina_testdata.py`, `engine/testdata/irina_*.yaml`,
`research/testdata/irina_*.yaml`, `cli/internal/check/`.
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
| M-2 | Parse `limits.ram` and `usage` (rejecting `observed`) in `kuberina-engine` and implement `--pack-memory-by request \| usage-p99 \| usage-peak \| limit` (`max(request, selected)` on RAM only; fall back to `request` when `usage` is absent; emit a warning when `limit` is selected for a Pod without `limits.ram`). Report per-node sum of memory `limits` next to `allocatable` and flag overcommitted nodes in `blueprint.yaml`. Update `--headroom` `--help` text to state that it reserves capacity for growth and does not prevent OOM kills. | `engine/src/parser.rs`, `engine/src/model.rs`, `engine/src/main.rs`, `engine/src/blueprint_yaml.rs`, `engine/tests/` | M-1 | Without `--pack-memory-by`, MSC Irina FFD seed fitness matches `1,587,653.1260` (full packing) and `2,311,466.1293` (`--headroom 20`) to the last digit; on one 64 GiB node with 16 Pods (`request: 4Gi`, `limit: 8Gi`), `request` places 16 Pods and `limit` places 8; `usage-p99` and `usage-peak` fall back to `request` when `usage` is absent; and `blueprint.yaml` reports per-node memory-limit sums and overcommitted status. |
| M-3 | Forward `--pack-memory-by` in `kuberina solve` and verify per-Pod packed memory and per-node memory-limit overcommit independently in `cli/internal/check` (`kuberina check`). Update `README.md` for `--pack-memory-by` and `--headroom`, and record the fixture and MSC Irina checks in `docs/references/sessions/` (closes [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). | `cli/internal/check/`, `cli/internal/solve/`, `cli/cmd/kuberina/`, `README.md`, `docs/references/sessions/` | M-2 | `kuberina check` reports the exact same per-Pod packed memory and overcommitted nodes as `kuberina-engine` with zero shared code, `README.md` and `docs/references/ir-v1.md` document `limits`, `usage`, `--pack-memory-by`, and `--headroom`, and a session record documents the runs. |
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
