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

---

## Intermediate representation and Kalena interoperability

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
**ROADMAP:** Phase 1 (v0.3.0) for the schema, Phase 3 (v0.5.0) for the pairing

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

## Paper corrections (`docs/references/PAPER.md`)

Do these items last, by the rule at the top of this file.

| ID | Task | Issue | Done when |
|---|---|---|---|
| P-1 | Replace the claim in §7 that 14,258 affinity constraints were satisfied | [#26](https://github.com/AlexanderSlokov/kuberina/issues/26) | §7 reports the instance and the results of `2026-11-01-irina-with-affinity.md`, and #26 is closed |

---

## External validation on the Alibaba GPU trace

**Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24) ·
**ROADMAP:** Phase 2 (v0.4.0) · **Plan:** `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`

| ID | Task | Changes | Depends on | Done when |
|---|---|---|---|---|
| X-11 | Retire the arrival-dependent `x6` scripts and add a verified Go snapshot generator that reproduces the `tuneUpPods` sequences of seeds 42 to 45 to the Pod. | `forge/cmd/` or `bench/alibaba/`, `docs/plans/benchmarks/alibaba-gpu-v2023/` | — | The generator matches all 43,335 arrivals of seeds 42 to 45 and writes IR snapshots for seeds 42 to 51 without running simulator scheduling cells. |
| X-12 | Remove the `arrival` shortcut from `--admission free`, pack GPU Pods before CPU-only Pods with consolidating device-aware best-fit decreasing, and let the trade move evict CPU-only Pods on GPU nodes. | `solver/src/main.rs`, `solver/src/packing.rs`, `solver/src/admission.rs`, `solver/src/admission_swap.rs`, `docs/references/ir-v1.md` | — | `--admission free` gives identical output with or without `arrival`, MSC Irina FFD seed fitness is unchanged to the digit, and `make test` passes. |
| X-13 | Align unplaced weights with GPU capacity on GPU-device clusters and keep uniform crossover within node capacity. | `solver/src/unplaced_term.rs`, `solver/src/phase2_ga.rs`, `solver/src/ga_crossover.rs` | X-12 | Placing more GPU never scores worse than placing more zero-GPU or smaller Pods, crossover produces zero capacity breaches on `nearly_full_cluster`, and `make test` passes. |
| X-14 | Run Experiment 1: pre-deployment node consolidation at 60%, 70%, 80%, and 90% GPU demand on seeds 42 to 45 against FGD, Best-Fit, and Random. | `bench/alibaba/`, `docs/plans/benchmarks/alibaba-gpu-v2023/`, `docs/references/sessions/` | X-11, X-12, X-13 | Kuberina places 100% of Pods (`unplaced = 0`) at every load level, the inspector reports zero violations, and a session record gives active nodes and stranded GPU next to FGD, Best-Fit, and Random. |
| X-15 | Run Experiment 2: 130% overload stress test on independent seeds 43 to 51 (seed 42 isolated as the calibration seed), reporting FGD online, Kuberina Phase 1 BFD, and Kuberina Phase 1 + GA. | `bench/alibaba/`, `docs/plans/benchmarks/alibaba-gpu-v2023/`, `docs/references/sessions/` | X-11, X-12, X-13 | A session record gives per-seed and mean ± standard deviation over seeds 43 to 51 for all three columns, with inspector validation and wall-clock cost. |

---

## Documentation (`README.md`, `docs/DESIGN.md`, component READMEs)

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

### D-4 — Correct the citation to `Appendix C.1`

`inspector/README.md:13` and `CHANGELOG.md:23` refer to "the Kalena interface contract
(Appendix C.1)" in `PAPER.md`. The paper has ten numbered sections and no appendices.

By the proof-of-work rule, the citation is incorrect, and the paper is correct. Remove
the reference, or write the appendix. You can write the appendix only after the Kalena
contract exists. That is Phase 3 work.

**Done when:** The citation refers to a section that exists, or the citation is removed.
