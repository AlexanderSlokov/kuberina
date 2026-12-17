# Kuberina Backlog

This file contains specific tasks that you can do. [ROADMAP.md](ROADMAP.md) tells *which
capability Kuberina will get, and in which release*. This file tells *which files you
must change to get there*. Each item gives the files that it changes and the condition at
which it is complete. When an item is complete, remove it from this file. Then write it
in [CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.

The items are in groups by the artifact that they change. The sequence of the groups
follows their dependencies. As `AGENTS.md` says, a task that adds a capability comes from
a ROADMAP item. A task that corrects an artifact that exists comes here directly, for
example an incorrect number, an old path, or a citation to a section that does not exist.

**The white paper is the last item. This sequence is a rule.**
`docs/references/PAPER.md` reports on the repository. It does not give directions to the
repository. Complete each section above the paper before you work on the paper. If you
write §6 and §7 again while the repository changes, you must write them two times. The
Borg paper came ten years after Borg for the same reason.

---

## Benchmark and test data (`bench/`)

### B-2 — Add Pod groups to the benchmark

**Issue:** [#9](https://github.com/AlexanderSlokov/kuberina/issues/9) ·
**ROADMAP:** Phase 1 (v0.3.0)

The file `bench/gen_irina_testdata.py` has no logic that makes gangs. The MSC Irina
workload has zero Pod groups. Thus, each published result runs with `|G| = 0`. Gang
Repair then does nothing in each generation, and Forward Checking has no group capacity
to examine. PAPER §8.5 says this. If the gang code has a regression, no part of the
repository fails.

The example in §4.5 is a 64-GPU training job: placing 60 of its Pods is worse than
placing none. The benchmark does not have this scenario.

**Done when:** The generator makes these gangs:

- Large GPU training gangs, with a size near the available GPU units but less.
- Medium gangs that fit on one node. They test co-location separately from spread.
- Minimum one gang that is too large to place. It makes the all-or-nothing rejection
  visible.

Also, `inspector/inspector.py` checks the all-or-nothing rule independently, as it does
for capacity and selectors.

S-2 blocks this item: the IR has no syntax for these gangs yet.

### B-3 — Move `alibaba-tune-sequence` out of the user CLI module

**ROADMAP:** Phase 3 (v0.5.0) ·
**RFC:** [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) (`D-6`)

`forge/cmd/alibaba-tune-sequence` is a benchmark tool for #24, not part of the user CLI.

**Changes:** `forge/cmd/alibaba-tune-sequence/` → `bench/alibaba/cmd/alibaba-tune-sequence/`,
`Makefile`, `bench/alibaba/adapter.py` (if paths reference `bin/alibaba-tune-sequence`).
**Done when:** `alibaba-tune-sequence` builds and passes its tests from `bench/alibaba/`,
and `forge/` (later `cli/`) contains only the user-facing CLI.

---

## Intermediate representation

### K-2 — Use the Kubernetes topology keys in topology spread

**Found:** 2026-10-31, during the first tutorial, at commit `c15a04c`.

The `kuberina-forge in` tool copies `topologyKey` without change. Thus, a Deployment
that spreads by zone has `topologyKey: topology.kubernetes.io/zone` in the IR. The
`compute_topology_spread_penalty` function (`solver/src/fitness.rs`) knows only `zone`
and `rack`. It gives a score of zero to all other keys.

On `forge/testdata/manifests`, the solver puts the two `trainer` replicas on `gpu-b` in
zone `az-2`. It leaves `gpu-a` in zone `az-1` empty, but that node is eligible. It
reports a topology spread penalty of 0.00. The declared `maxSkew` is 1, and the actual
skew is 2. `docs/references/ir-v1.md` does not tell which keys are valid.
`inspector/inspector.py` does not check spread.

**Changes:** `docs/references/ir-v1.md` §3, `forge/internal/forgein/convert.go` or
`solver/src/fitness.rs`, `inspector/inspector.py`.
**Done when:** These conditions are true:

- The IR specification lists the accepted keys.
- The solver gives a score to a spread on `topology.kubernetes.io/zone` from a manifest,
  against the node zones.
- A regression test covers the `forge/testdata` case.
- The inspector reports the skew of each spread group.

### K-1 — Optional `observed` usage block in the workload IR

**Issue:** [#13](https://github.com/AlexanderSlokov/kuberina/issues/13) ·
**ROADMAP:** Phase 1 (v0.3.0)

PAPER §8.1 names "No Runtime Feedback Loop" as a limitation. It asks operators to select
a trigger for a new plan, for example "event-driven (when utilization deviation exceeds a
threshold)". The IR cannot hold observed usage. Thus, the feedback and the trigger have
no input. `docs/DESIGN.md:469` lists the same idea as a future topic.

Add an optional `observed` block next to `requests`. It contains these fields:

- A retention `window`.
- The `p50`, `p95`, `p99`, and `peak` vectors, in the 8-dimensional `ResourceVector`
  shape that exists.
- `exceeded_request_fraction`.

If the block is absent, the behavior is the same as before, to the byte.

Kuberina must not read telemetry directly. It must not plan again automatically. The
value of the blueprint is that a team examines it. A planner that makes new plans from
live metrics without notice loses that value. Kuberina reads the block from a file, as
it reads all other input.

**Done when:** These conditions are true:

- The parser reads and writes the block without change.
- An absent block changes nothing.
- `inspector/inspector.py` reports, for each node, the difference between request and
  observed usage. It shows this next to the utilization heatmap. Thus, operators can see
  an old blueprint in the tool that they use already.

This item does not include the selection of what to pack against (`--pack-against p95`).
A change of the packing input changes what the feasibility proof guarantees. That
decision waits for real data.

---

## Solver search quality (`solver/src/`)

**ROADMAP:** Phase 1 (v0.3.0), *Search quality and termination* ·
**Evidence:** `docs/references/sessions/2026-11-01-irina-with-affinity.md`

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| S-1 | Change affinity targets and spread groups to indices one time at load. Then evaluate only the part that a mutation changes. | `solver/src/model.rs`, `target_resolution.rs`, `fitness.rs` | — | The MSC Irina seed fitness and final fitness are the same as at `096177e`, to the last digit, in the two configurations. One call of `compute_fitness` takes less than 1 ms on the FFD seed. |

S-1 gets its own GitHub issue and its own work session, after #24. It does not block
#24. The Alibaba `openb_pod_list_default` trace has no affinity rule and no topology
spread rule, and these two terms cause all of the measured fitness cost. On the Alibaba
instance at `e5f520f`, the stranded-GPU term takes 0.787 ms and the device overflow
check takes 0.765 ms of the 3.568 ms of one evaluation
(`docs/references/sessions/2026-11-03-alibaba-scale-check.md`).

---

## Engine rename and ASD-STE100 output (`solver/` → `engine/`)

**ROADMAP:** Phase 3 (v0.5.0) ·
**RFC:** [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) (`D-1` to `D-4`, `D-7`)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| E-1 | Rename `solver/` to `engine/` and `kuberina-solver` to `kuberina-engine`. Remove the `plan` subcommand, add `--out` (default `blueprint.yaml`), and rewrite all CLI output, `--help` strings, docstrings, and blueprint YAML banners to ASD-STE100 without maritime metaphors. | `solver/` → `engine/`, `engine/Cargo.toml`, `engine/src/main.rs`, `engine/src/blueprint_yaml.rs`, `Makefile` | — | `kuberina-engine --infra ... --workloads ... --out blueprint.yaml` passes all unit tests, reproduces MSC Irina fitness values to the digit, and contains no maritime metaphors in CLI output or generated YAML. |

---

## Unified Go CLI and verifier (`forge/` → `cli/`, retiring `inspector/`)

**ROADMAP:** Phase 3 (v0.5.0) ·
**RFC:** [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) (`D-1` to `D-7`)

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| C-1 | Extend Go IR types (`internal/ir`) to distinguish omitted unconstrained node capacities from `0.0`, support `arrival` on `Pod`, parse full IR v1 quantity strings, and lock schema conformance with golden tests against `docs/references/ir-v1.md`. | `forge/internal/ir/` | B-3 | Golden tests cover every field, unit, default, and unknown-field error in `docs/references/ir-v1.md`. |
| C-2 | Port independent constraint verification and HTML heatmap rendering to Go (`internal/check`): Phase 0 DaemonSet subtraction, 8-dimension capacity, `nodeSelector`, exhaustive memoized `gpuDevices` search, Kubernetes-semantics affinity counting, and `in-order` / `free` admission checks. | `forge/internal/check/` | C-1 | Unit tests cover every check independently of `engine/`, and all HTML and console labels follow ASD-STE100. |
| C-3 | Verify parity of Go `internal/check` against Python `inspector/` on MSC Irina, the 16 Alibaba consolidation blueprints, and the 20 Alibaba overload blueprints; then delete `inspector/`. | `inspector/` (deleted), `Makefile` | C-2 | Recorded parity check confirms zero differences in verdicts and violation counts across all 37 blueprints, `inspector/` is removed, and `make test` passes without Python for CLI verification. |
| C-4 | Rename `forge/` to `cli/` (`bin/kuberina`) and expose the four ASD-STE100 commands: `convert`, `solve` (invoking `kuberina-engine` and running `check` automatically by default), `check` (with optional `--html`), and `render` (using `--blueprint`). | `forge/` → `cli/`, `Makefile` | B-3, C-3, E-1 | `bin/kuberina` implements `convert`, `solve`, `check`, and `render` with ASD-STE100 `--help` and output strings; `kuberina solve` fails if post-solve `check` detects a violation; `make test` passes. |

---

## Documentation (`README.md`, `docs/DESIGN.md`, tutorials, ADRs)

### D-2 — Close the question of requests or limits

**Issue:** [#10](https://github.com/AlexanderSlokov/kuberina/issues/10)

`docs/DESIGN.md:357` still has this open question: "Kuberina dùng requests hay limits
để tính toán bin packing?" The solver gives the answer. `parser.rs` reads `requests`.
The parser, the model, and the test data files do not use `limits`.

The decision is correct. Record it with its consequence:

- Packing against requests uses the same arithmetic as the admission of
  `kube-scheduler`. Thus, a blueprint is feasible in the same conditions that the cluster
  accepts.
- The feasibility proof covers reserved capacity. It does not cover peak consumption.
  Burstable Pods can use more than their requests, up to their limits. Thus, a node at
  100% of requests can go above its capacity.
- The claim of the paper, "zero constraint violations", seems stronger than a model
  based on requests can support.

**Done when:** §5 gives the decision, the reason for it, and that consequence. §5 names
`--headroom` as the mitigation for bursts. At this time, the documentation shows the flag
only as a Resource Canal and autoscaling feature. This is its second and more specific
function.

**Follow-on, not necessary for this item:** If Kuberina reads `limits` one day, do not
pack against them. Use them to report the burst exposure of each node:
`Σ(limit − request)` over the Pods on the node. This tells an operator which nodes have
the most runtime overcommit. The packing model does not change.

### D-5 — Update user documentation and ADRs for `kuberina` and `kuberina-engine`

**ROADMAP:** Phase 3 (v0.5.0) · **Depends on:** C-4, E-1 ·
**RFC:** [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md)

**Changes:** `README.md`, `docs/tutorials/plan-your-first-cluster.md`,
`docs/references/ir-v1.md`, `docs/explanation/adr/`.
**Done when:** Every command example in `README.md` and the tutorial runs cleanly with
`kuberina` (`convert`, `solve`, `check`, `render`) and `blueprint.yaml`, and no user
workflow requires Python or `uv`.

---

## Paper corrections (`docs/references/PAPER.md`)

Do these items last, by the rule at the top of this file.

| ID | Task | Issue / Depends on | Done when |
|---|---|---|---|
| P-1 | Close [#26](https://github.com/AlexanderSlokov/kuberina/issues/26) now that `PAPER.md` §6 reports the instance and results of `2026-11-01-irina-with-affinity.md` and `2026-11-08-ga-moves-within-capacity.md` | [#26](https://github.com/AlexanderSlokov/kuberina/issues/26) | Issue #26 is closed on GitHub |
| P-2 | Update toolchain component names in `PAPER.md` and `docs/references/paper/` (`kuberina` Go CLI with integrated Go verifier, `kuberina-engine` Rust core) after the RFC-0002 implementation ships | Depends on C-4, E-1, D-5 | `PAPER.md` and `PAPER.pdf` match the shipped `cli/` and `engine/` repository layout and pass `make paper-test` |
