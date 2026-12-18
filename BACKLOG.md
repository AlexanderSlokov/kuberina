# Kuberina Backlog

This file contains specific tasks that an agent or contributor can execute.
[ROADMAP.md](ROADMAP.md) states *which capability Kuberina gets, and in which release*.
This file states *which files change, which prerequisites apply, and when each task is
complete*. When a task is complete, remove it from this file and write the result in
[CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.

The sections follow **execution and dependency order**, grouped by the artifact that each
stage changes:

1. **`v0.5.0` foundation (`RFC-0002`):** Rename `solver/` → `engine/` and `forge/` →
   `cli/`, port verification from Python `inspector/` to Go `cli/internal/check`, delete
   `inspector/`, and ship the four ASD-STE100 commands (`convert`, `solve`, `check`,
   `render`). **Do these tasks before adding new checks or refactoring engine internals**,
   so no code is written into deleted Python files or pre-rename paths.
1. **`v0.6.0` engine speed, constraint completeness, and memory safety (`S-1`, `K-2`,
   `B-2`, `M-1` to `M-3`, `K-1`):** Build on the `engine/` and `cli/internal/check`
   packages from `v0.5.0`. Note that **`S-1` must complete before `B-2`**, because `S-1`
   checks for zero fitness regression against the current MSC Irina dataset before `B-2`
   adds Pod groups to that dataset.
1. **White paper updates (`docs/references/PAPER.md`):** **Always last. This sequence is a
   rule.** `PAPER.md` reports on the repository as it exists. Complete every code and
   documentation task of a milestone before updating `PAPER.md`.

---

## Stage 1 — `v0.5.0` unified Go CLI, Go verifier, and ASD-STE100 overhaul ([RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md))

### 1A. Benchmark helper isolation (`bench/`)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| B-3 | Move `alibaba-tune-sequence` out of `forge/cmd/` into `bench/alibaba/cmd/alibaba-tune-sequence` so the CLI directory holds only the user-facing product CLI. Keep the compiled binary output at `bin/alibaba-tune-sequence` for `bench/alibaba/tuned_sequence.py`. | `forge/cmd/alibaba-tune-sequence/` → `bench/alibaba/cmd/alibaba-tune-sequence/`, `Makefile` | — | `go test ./bench/alibaba/...` passes, `Makefile` builds `bin/alibaba-tune-sequence` from `bench/alibaba/`, and `make bench-test` passes. |

### 1B. Rust engine rename and ASD-STE100 output (`solver/` → `engine/`)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| E-1 | Rename `solver/` to `engine/` and binary/crate `kuberina-solver` to `kuberina-engine`. Remove the `plan` subcommand so `kuberina-engine` accepts flat flags (`--infra`, `--workloads`, `--out` defaulting to `blueprint.yaml`, `--headroom`, `--admission`, `--no-ga`, `--no-repair`). Rewrite all CLI output, `--help` strings, docstrings, and blueprint YAML banners to ASD-STE100 without maritime metaphors. Update `Makefile` and `bench/` paths from `solver/` and `kuberina_solution.yaml` to `engine/` and `blueprint.yaml`. | `solver/` → `engine/`, `engine/Cargo.toml`, `engine/src/main.rs`, `engine/src/blueprint_yaml.rs`, `engine/tests/integration.rs`, `Makefile`, `bench/mathematical_proof.py`, `bench/alibaba/consolidation_eval.py`, `bench/alibaba/overload_eval.py`, `bench/alibaba/prefix_search.py`, `bench/README.md` | — | `kuberina-engine` passes `cargo test` and `cargo clippy -- -D warnings`, reproduces MSC Irina FFD seed fitness to the last digit (`1,587,653.1260` full packing and `2,311,466.1293` with `--headroom 20`), emits zero maritime metaphors, and `bench-test` passes. |

### 1C. Unified Go CLI and Go verifier (`forge/` → `cli/`, retiring `inspector/`)

*Note:* Rename `forge/` to `cli/` in `C-1` **before** writing `cli/internal/check` in
`C-3` so Go import paths (`github.com/AlexanderSlokov/kuberina/cli/...`) are written once.

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| C-1 | Rename `forge/` to `cli/`, build `bin/kuberina`, rename subcommands `in` → `convert` and `out` → `render` (reading `--blueprint`), and rewrite existing Go `--help` strings, docstrings, and stderr messages to ASD-STE100. | `forge/` → `cli/`, `Makefile` | B-3 | `go test ./cli/...` and `go vet ./cli/...` pass, and `bin/kuberina convert` and `bin/kuberina render` pass existing integration tests. |
| C-2 | Extend `cli/internal/ir` to distinguish omitted unconstrained node capacities (`+Inf`) from explicit `0.0`, add `Arrival *int` on `Pod`, accept full IR v1 Kubernetes quantity strings on read, and enforce `KnownFields(true)` with golden schema conformance tests against `docs/references/ir-v1.md`. | `cli/internal/ir/` | C-1 | Golden unit tests verify every document kind, unit, omitted-vs-zero capacity rule, `arrival`, and unknown-field error in `docs/references/ir-v1.md`. |
| C-3 | Implement independent blueprint verification and HTML heatmap generation in `cli/internal/check` and expose `kuberina check --infra ... --workloads ... --blueprint ... [--html ...]`. Cover Phase 0 DaemonSet subtraction, 8-dimension capacity, `nodeSelector`, exhaustive memoized `gpuDevices` search, Kubernetes-semantics affinity counting, and `in-order` / `free` admission checks. | `cli/internal/check/`, `cli/cmd/kuberina/` | C-2 | Unit tests cover every check with zero shared code with `engine/`, and all console and HTML labels follow ASD-STE100. |
| C-4 | Verify parity of `kuberina check` against Python `inspector/inspector.py` on MSC Irina, the 16 recorded Alibaba consolidation blueprints, and the 20 recorded Alibaba overload blueprints. Switch `bench/alibaba/consolidation_eval.py`, `bench/alibaba/overload_eval.py`, and `Makefile` (`full-pipeline`) to run `bin/kuberina check`, then delete `inspector/`. | `inspector/` (deleted), `bench/alibaba/consolidation_eval.py`, `bench/alibaba/overload_eval.py`, `Makefile` | C-3, E-1 | Parity check records zero differences in verdicts and violation counts across all 37 blueprints, `inspector/` is deleted, and `make test` passes without Python for CLI verification. |
| C-5 | Add `kuberina solve` to `cli/cmd/kuberina/`. `kuberina solve` locates and invokes `kuberina-engine` (`--engine`, `KUBERINA_ENGINE`, sibling directory of `kuberina`, or `PATH`) and runs `cli/internal/check` automatically on the output `blueprint.yaml` before exiting `0`. | `cli/cmd/kuberina/`, `cli/internal/solve/`, `Makefile` | C-4, E-1 | `kuberina solve` runs `kuberina-engine` + automatic `check` end-to-end, returns a non-zero exit code if verification detects any hard violation, and has unit tests using a named fake engine runner. |

### 1D. `v0.5.0` user documentation (`README.md`, tutorials, ADRs)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| D-5 | Update `README.md`, `docs/tutorials/plan-your-first-cluster.md`, `docs/references/ir-v1.md` (including a note that `research/` is the historical pre-v1 prototype), and `docs/explanation/adr/` for `kuberina` (`convert`, `solve`, `check`, `render`), `kuberina-engine`, and `blueprint.yaml`. | `README.md`, `docs/tutorials/plan-your-first-cluster.md`, `docs/references/ir-v1.md`, `docs/explanation/adr/README.md` | C-5 | Every command example in `README.md` and the tutorial runs cleanly with `bin/kuberina`, and no user workflow mentions `kuberina-forge`, `kuberina_solution.yaml`, or Python `inspector.py`. |

---

## Stage 2 — `v0.6.0` engine speed, constraint completeness, and memory safety

*Prerequisites:* Do these tasks **after** Stage 1 (`E-1` and `C-4`) so all edits land in
`engine/` and `cli/internal/check`. Complete **`S-1` before `B-2`** so `S-1` verifies exact
fitness parity on the current MSC Irina dataset before `B-2` regenerates MSC Irina.

### 2A. Engine fitness performance (`engine/src/`)

**ROADMAP:** Phase 2 (`v0.6.0`), *Search speed and quality* ·
**Evidence:** `docs/references/sessions/2026-11-01-irina-with-affinity.md`

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| S-1 | Convert affinity targets and topology spread groups to integer indices once at load time, and evaluate only the delta that a mutation changes. (**Run before `B-2`.**) | `engine/src/model.rs`, `engine/src/target_resolution.rs`, `engine/src/fitness.rs` | E-1 | MSC Irina seed fitness and final fitness match commit `7da3068` to the last digit in both full-packing and `--headroom 20` modes, and one call of `compute_fitness` takes less than `1 ms` on the FFD seed (down from `12.3 ms`). Recorded in `docs/references/sessions/`. |

### 2B. Topology spread and gang verification (`cli/` + `engine/` + `bench/`)

#### K-2 — Support standard Kubernetes topology keys in `topologySpread`

**ROADMAP:** Phase 2 (`v0.6.0`) · **Depends on:** C-4, E-1 ·
**Found:** 2026-10-31 at commit `c15a04c`

`kuberina convert` copies `topologyKey` verbatim (for example,
`topology.kubernetes.io/zone`), while `compute_topology_spread_penalty` in
`engine/src/fitness.rs` recognizes only `"zone"` and `"rack"` and scores `0.00` on all
other keys. On `cli/testdata/manifests`, both `trainer` replicas land in `az-2` while
eligible `az-1` stays empty (`maxSkew: 1`, actual skew `2`, reported penalty `0.00`).

**Changes:** `docs/references/ir-v1.md` §3, `cli/internal/` or `engine/src/fitness.rs`,
`cli/internal/check/`.
**Done when:**
- `docs/references/ir-v1.md` lists the accepted `topologyKey` values and how they map to
  node fields or labels.
- `kuberina-engine` scores `topology.kubernetes.io/zone` and `kubernetes.io/hostname`
  correctly, with a regression test on `cli/testdata/manifests`.
- `kuberina check` reports the actual skew of each `topologySpread` group.

#### B-2 — Add Pod groups (gangs) to the MSC Irina benchmark

**Issue:** [#9](https://github.com/AlexanderSlokov/kuberina/issues/9) ·
**ROADMAP:** Phase 2 (`v0.6.0`) · **Depends on:** C-4, E-1, **S-1**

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

### 2C. Memory packing and usage divergence (`cli/` + `engine/`)

**Issues:** [#13](https://github.com/AlexanderSlokov/kuberina/issues/13),
[#28](https://github.com/AlexanderSlokov/kuberina/issues/28) (decided),
[#29](https://github.com/AlexanderSlokov/kuberina/issues/29) ·
**ROADMAP:** Phase 2 (`v0.6.0`), *Memory safety*

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| M-1 | Add optional `limits` (`ram`) to workload declarations and rename `observed` to `usage` outright with no alias in IR v1. Update `kuberina convert` to emit `limits.ram` from `resources.limits.memory`, and update fixtures that still use `observed`. | `docs/references/ir-v1.md`, `cli/internal/ir/`, `cli/internal/`, `cli/testdata/`, `engine/testdata/` | C-2 | Golden unit tests in `cli/internal/ir/` accept `limits.ram` and `usage`, reject `observed` with an unknown-field error naming `observed`, and `kuberina convert` writes `limits.ram` from Kubernetes manifests. |
| M-2 | Parse `limits.ram` and `usage` (rejecting `observed`) in `kuberina-engine` and implement `--pack-memory-by request \| usage-p99 \| usage-peak \| limit` (`max(request, selected)` on RAM only; fall back to `request` when `usage` is absent; emit a warning when `limit` is selected for a Pod without `limits.ram`). Report per-node sum of memory `limits` next to `allocatable` and flag overcommitted nodes in `blueprint.yaml`. Update `--headroom` `--help` text to state that it reserves capacity for growth and does not prevent OOM kills. | `engine/src/parser.rs`, `engine/src/model.rs`, `engine/src/main.rs`, `engine/src/blueprint_yaml.rs`, `engine/tests/` | E-1, M-1 | Without `--pack-memory-by`, MSC Irina FFD seed fitness matches `1,587,653.1260` (full packing) and `2,311,466.1293` (`--headroom 20`) to the last digit; on one 64 GiB node with 16 Pods (`request: 4Gi`, `limit: 8Gi`), `request` places 16 Pods and `limit` places 8; `usage-p99` and `usage-peak` fall back to `request` when `usage` is absent; and `blueprint.yaml` reports per-node memory-limit sums and overcommitted status. |
| M-3 | Forward `--pack-memory-by` in `kuberina solve` and verify per-Pod packed memory and per-node memory-limit overcommit independently in `cli/internal/check` (`kuberina check`). Update `README.md` for `--pack-memory-by` and `--headroom`, and record the fixture and MSC Irina checks in `docs/references/sessions/` (closes [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). | `cli/internal/check/`, `cli/internal/solve/`, `cli/cmd/kuberina/`, `README.md`, `docs/references/sessions/` | C-5, D-5, M-2 | `kuberina check` reports the exact same per-Pod packed memory and overcommitted nodes as `kuberina-engine` with zero shared code, `README.md` and `docs/references/ir-v1.md` document `limits`, `usage`, `--pack-memory-by`, and `--headroom`, and a session record documents the runs. |
| K-1 | Display per-node divergence between declared `requests` and recorded `usage` alongside the utilization heatmap in `kuberina check --html` ([#13](https://github.com/AlexanderSlokov/kuberina/issues/13), [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). | `cli/internal/check/` | C-4, M-3 | `kuberina check --html` displays per-node divergence between `requests` and `usage`, and an absent `usage` block leaves all outputs unchanged. |

---

## Stage 3 — White paper updates (`docs/references/PAPER.md`)

**Do each paper item only after its upstream repository tasks are complete.**

| ID | Task | Issue / Depends on | Done when |
|---|---|---|---|
| P-2 | Update toolchain component names and pipeline figure in `docs/references/PAPER.md`, `docs/references/paper/main.tex`, and `docs/references/paper/fig_pipeline.py` (`kuberina` Go CLI with integrated Go verifier, `kuberina-engine` Rust core, `blueprint.yaml`) | Depends on C-5, E-1, D-5 | `PAPER.md`, `fig1_pipeline.svg`, and `PAPER.pdf` match the shipped `cli/` and `engine/` repository state and pass `make paper-test` |
