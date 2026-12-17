# Kuberina Roadmap

This document gives the development path for Kuberina. It has one section for each major
architectural milestone.

## Phase 1: Kuberina Forge and hexagonal architecture (v0.3.0)

**Goal:** Make Kuberina a complete compiler pipeline, similar to `rustc` that emits LLVM
IR. Isolate the core domain of the solver.

### 1. `kuberina-forge` (Go CLI)

The `kuberina-forge` tool is the frontend. [ADR-0001](docs/explanation/adr/0001-go-component-is-a-cli.md)
sets its scope. The in-cluster operator is part of the Kuberina Integration Platform
(KIP). KIP is a different repository, and its source is closed.

[x] *Forge-in (frontend):* Read Kubernetes manifests from files, directories, or stdin.
Write standard Kuberina IR. For Helm and Kustomize, use the pipe:
`helm template | kuberina-forge in -`.

[x] *Forge-out (backend and linker):* Read the blueprint of the solver. Write the
original manifests again, with a required `nodeAffinity` that keeps each workload on its
planned nodes.

[x] Change the name of `--pareto p` to `--headroom h`.

[x] *Explicit Pod groups in the IR:* A `groups:` block makes `min_members` and
`colocate` available in a workload file. Thus, a workload file can declare partial gang
admission and forced co-location.

[ ] *Hexagonal architecture refactor:* Change the structure of the `kuberina-solver`
(Rust) code to ports and adapters. This will separate the domain core (FFD, GA, CSP)
from the input and output code (parsers, file writers).

[ ] *Stable CLI and IR surface.* Breaking changes to the interfaces that operators use
must occur at a release boundary. Version 0.3.0 is the last boundary before
`kuberina-forge` makes these interfaces fixed. [`docs/references/ir-v1.md`](docs/references/ir-v1.md)
gives the normative surface. [ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md)
controls it.

[ ] *Native Helm and Kustomize rendering:* An optional alternative to the pipe. It waits
until operators ask for it. The same applies to the ingestion of cloud API state (AWS,
GCP).

  - *Optional `observed` usage block:* An additive record for each Pod of its
    steady-state consumption: percentiles, peak, and the fraction of the window above the
    request. It uses the 8-dimensional vector shape that exists. If the block is absent,
    the behavior does not change. **Schema shipped.** Packing against it is planned for
    v0.4.0 as `--pack-memory-by` ([#29](https://github.com/AlexanderSlokov/kuberina/issues/29)).

- **Search quality and termination.** The search behavior of the optimizer, separate
  from the interfaces around it.
  - *Improvement threshold on early stop:* The convergence test accepted each
    improvement as progress, also a very small improvement. Thus, a run that gained
    approximately 0.0003 in fitness did not stop early. It used its full generation
    budget for a fraction of a percent. Now the test uses a relative threshold. **Shipped.**
  - *Multi-restart (bet-and-run) driver:* The analysis for the threshold above found
    that the GA makes its progress after the first plateau as rare, memoryless events.
    In this condition, restarts are better than one long run. With the same total
    budget, several independent seeds of a few hundred generations each search several
    basins. One long run stays in one basin. See
    `docs/references/papers/ga-termination-criteria.md` §4 and §7.
  - *Cost of fitness evaluation:* Change affinity targets and topology spread groups to
    indices one time, when the solver loads the input. Evaluate only the part that a
    mutation changes. With affinity, one fitness evaluation takes 12.3 ms on MSC Irina.
    The affinity term uses 73% of that time. See
    `docs/references/sessions/2026-11-01-irina-with-affinity.md`.
  - *Objective weights from term ranges:* Fragmentation gives 99.35% of the fitness of
    MSC Irina, and affinity gives 0.30%. Thus, the GA removes only 5% of the affinity
    violations. Derive each weight from the measured range of its term. Record the
    derivation.
  - *An operator that can make a node empty:* The node count is the term with the
    highest weight in the objective. To decrease it, the solver must move all Pods off a
    node at the same time. A mutation that moves one Pod gets to that state with almost
    zero probability. In both benchmark configurations, the number of active nodes does
    not change from the first generation to the last. An operator that empties a node
    in one coordinated move can let the GA improve the term that has the highest weight.

## Phase 2: Distributed solving and agnostic targets (v0.4.0)

**Goal:** Move heavy optimization work away from expensive operational environments.
Make the solver general for targets that are not Kubernetes.

- **gRPC and Protobuf integration:** Change the communication between `kuberina-forge`
  (agent) and `kuberina-solver` (engine) from static YAML files to streaming gRPC with
  Protobuf.
- **Platform agnosticism:** The solver operates only on Kuberina IR. Thus, extend the
  optimization to different orchestrators, for example Proxmox, HashiCorp Nomad, HPC
  environments (Slurm), and IoT edge provisioning.
- **Cloud-to-edge distributed computation:**
  - Deploy small `kuberina-forge` agents in expensive cloud environments. The agents
    collect state and telemetry.
  - Send the IR through gRPC to local or on-premise `kuberina-solver` instances. The
    heavy genetic algorithm calculations run there at zero cloud cost.
  - Send the final `blueprint` back to the cloud for execution. This gives more
    operational security and less compute cost.

[ ] **External validation on production traces** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24)).
Run Kuberina on the production cluster data of Alibaba. Compare the result with the
published results of the Alibaba team.

  - Plan: `docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md`.
  - *Alibaba `cluster-trace-gpu-v2023`:* The FGD simulator gives the published seed-42
    result of FGD. The trace adapter writes the instance as IR. Pre-deployment node
    consolidation at 60% to 90% GPU demand (`unplaced = 0`, 114.5 to 270.3 GPU servers
    freed vs FGD) and the 130% overload evaluation on independent seeds 43 to 51 (`97.45%`
    Phase 1 BFD, `99.28%` Phase 1 + GA vs `95.40%` online FGD, with seed 42 isolated for
    calibration) are recorded and added to `PAPER.md` §7. **Done.**
  - *GPU model for each device:* A fractional GPU request must fit on one device.
    **Shipped.**
  - *Admission:* When the demand is more than the capacity, the solver can leave Pods
    unplaced, in arrival sequence or by free selection. **Shipped.**
  - *Snapshot packing and overload operators:* Free admission plans from a device-aware
    best-fit decreasing seed without reading `arrival`, places GPU Pods before CPU-only
    Pods, allows the trade move to evict CPU-only Pods on GPU nodes, aligns unplaced
    weights with GPU capacity, and keeps crossover within capacity.
  - *The verdict on the GA:* On seed 42, compare the in-order walk with a re-plan by the
    GA. **Done.** The GA lost in arrival sequence. The Founder kept the GA
    ([ADR-0003](docs/explanation/adr/0003-ga-must-beat-the-walk.md)) and reports Phase 1
    alone next to Phase 1 with the GA on the snapshot experiments.
  - *White paper v2 preprint (`docs/references/PAPER.md`, `docs/references/PAPER.pdf`):*
    Replace non-scholarly citations with peer-reviewed references, state the algebraic
    properties of the v0.4.0 objective function, generate vector figures from recorded
    benchmark outputs, and compile a two-column LaTeX PDF for Zenodo v2. **Done.**
  - *Later traces:* `cluster-trace-gpu-v2026`, then `cluster-trace-v2018`.

[ ] **Memory safety and clearer names** ([#28](https://github.com/AlexanderSlokov/kuberina/issues/28)).
Let operators select the level of protection from OOM kills that a plan gives. Give the
names that operators see a meaning that does not need the history of the project. The
two changes ship together, after the decision on #28.

  - *Pack memory by a selected value* ([#29](https://github.com/AlexanderSlokov/kuberina/issues/29)):
    `--pack-memory-by request | usage-p99 | usage-peak | limit`, an optional memory
    limit in the IR, and the name `usage` in place of `observed`.
  - *`--headroom` for growth only:* The flag keeps its rule. Its documentation says that
    it does not prevent OOM kills.
  - *Change the name of `kuberina-forge` to `kuberina-manifest`*
    ([#30](https://github.com/AlexanderSlokov/kuberina/issues/30); superseded by
    [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md), which renames
    the Go CLI to `kuberina` and the Rust binary to `kuberina-engine`).

## Phase 3: Unified Go CLI and ASD-STE100 command names (v0.5.0)

**Goal:** Make one Go binary (`kuberina`) the single user-facing CLI for Kuberina. Keep
the Rust binary (`kuberina-engine`) strictly as an optimization engine that reads Kuberina
IR and writes `blueprint.yaml`. Design specification:
[RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) (accepted).

- **Port `inspector` from Python to Go:** Move independent blueprint verification and
  HTML dashboard generation into the Go CLI. Users no longer need Python or `uv` to
  validate a blueprint. Python remains for `bench/` and `research/`.
- **Strict boundary between Go and Rust:** The Go CLI owns every external workflow
  (manifest conversion, validation, reports, and manifest output). The Rust binary knows
  only Kuberina IR input and blueprint output.
- **ASD-STE100 naming overhaul:** Rename the Go binary, the Rust binary, and all CLI
  subcommands and flags to literal ASD-STE100 terms that state their exact function
  without metaphors.

## Retired milestones

### Kalena interoperability (retired 2026-12-17)

Earlier versions of this roadmap included a Phase 3 milestone (`v0.5.0`) to connect
Kuberina with Kalena. In that earlier plan, Kalena operated as a runtime cluster
resource manager (a "Borg-at-home" system) that reclaimed unused capacity.

Kuberina no longer has a roadmap to integrate with Kalena. The Kalena project changed
its scope to a different task and no longer manages cluster capacity at runtime. The
reviewed-artifact rule stays in effect: Kuberina reads files, writes files, and does not
connect to a live cluster or start a new plan automatically.
