# Kuberina Roadmap

This document gives the development path for Kuberina. The milestones follow their
technical prerequisites:

1. Shipped releases (`v0.3.0`, `v0.4.0`, and `v0.5.0`).
1. `v0.6.0`: Refactor `kuberina-engine` into hexagonal ports and adapters, add selectable
   Simulated Annealing alongside the Genetic Algorithm, improve search speed and objective
   scaling, add memory-packing safety, and run later production traces.
1. `v0.7.0`: Add safe workload transition planning (`Blueprint A` → `Blueprint B`) so all
   Day-1 and Day-2 Kuberina IR v1 and CLI fields settle before the `v1.0.0` freeze.
1. `v1.0.0`: Freeze the Kuberina IR v1 and `kuberina` CLI contracts
   ([ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md)) and publish
   the normative IR v1 JSON Schema.
1. `v1.x` (`v1.1+`): Add remote gRPC solving and non-Kubernetes adapters on top of the
   frozen `v1.0.0` GA contracts and hexagonal engine ports.

---

## Shipped milestones

### `v0.3.0` — IR v1 compiler pipeline (shipped 2026-11-01)

- [x] **Go manifest frontend and linker (`kuberina-forge`):** Read Kubernetes manifests
  from files, directories, or stdin (`helm template | kuberina-forge in -`) and emit
  Kuberina IR v1. Link a feasible blueprint back onto manifests as a required
  `nodeAffinity` ([ADR-0001](docs/explanation/adr/0001-go-component-is-a-cli.md)).
- [x] **Normative Kuberina IR v1 specification:** [`docs/references/ir-v1.md`](docs/references/ir-v1.md)
  and [ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md), with
  `deny_unknown_fields`, explicit `groups:` gang blocks ([#9](https://github.com/AlexanderSlokov/kuberina/issues/9)),
  and the optional `observed:` usage schema ([#13](https://github.com/AlexanderSlokov/kuberina/issues/13)).
- [x] **Capacity headroom and relative early stopping:** Renamed `--pareto` to
  `--headroom`, added deterministic feasibility exit codes (`0`, `1`, `2`), and added a
  relative improvement threshold on GA early stopping (`4.9x` speedup on MSC Irina).

### `v0.4.0` — Per-device GPU packing and Alibaba trace validation (shipped 2026-12-02)

- [x] **Per-device fractional GPU model:** `gpuDevices` on nodes and `gpuMilli` on
  workloads check that every fractional GPU request fits on physical cards.
- [x] **Overload admission and snapshot operators:** `--admission in-order` and
  `--admission free`, device-aware BFD seeding, GPU-first overload packing, CPU-blocker
  eviction trades, and capacity-safe GA crossover and mutations.
- [x] **Alibaba `cluster-trace-gpu-v2023` benchmark ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24)):**
  Reproduced published FGD results on seed 42, freed 114.5 to 270.3 GPU servers at 60% to
  90% load (`unplaced = 0`), and reached `99.28%` GPU allocation at 130% overload across
  seeds 43 to 51 (`97.45%` Phase 1 alone vs `95.40%` online FGD;
  [ADR-0003](docs/explanation/adr/0003-ga-must-beat-the-walk.md)).
- [x] **White paper Preprint v2 and v3 (`docs/references/PAPER.md`, `PAPER.pdf`):**
  Published peer-reviewed citations, algebraic analysis of `f_frag`, and reproducible
  vector figures on Zenodo.

### `v0.5.0` — Unified Go CLI, Go verifier, and ASD-STE100 names (shipped 2026-12-29)

- [x] **Isolate benchmark helpers (`B-3`):** Moved `alibaba-tune-sequence` from the CLI
  module into `bench/alibaba/`.
- [x] **Rename and clean `kuberina-engine` (`E-1`):** Renamed `solver/` to `engine/`,
  removed the `plan` subcommand, added `--out` (default `blueprint.yaml`) and `--version`,
  and rewrote all CLI output, `--help` text, docstrings, and YAML banners to concise
  Terraform-style ASD-STE100 with automatic TTY ANSI color and `--no-color` (`NO_COLOR`)
  support.
- [x] **Port verification and HTML reports to Go (`C-1` to `C-4`):** Renamed `forge/` to
  `cli/`, extended `cli/internal/ir` for omitted unconstrained capacities and `arrival`,
  implemented independent verification in `cli/internal/check`, proved exact parity (0
  differences) across MSC Irina and all 36 recorded Alibaba blueprints, and deleted Python
  `inspector/`.
- [x] **Expose the four ASD-STE100 commands (`C-1`, `C-5`, `D-5`, `P-2`):** Shipped
  `kuberina convert`, `kuberina solve` (invoking `kuberina-engine` and running `check`
  automatically), `kuberina check` (with optional `--html`), `kuberina render`, and
  `kuberina version`, sharing Terraform-style terminal formatting and `--no-color`, and
  updated all user documentation and `docs/references/PAPER.md`.

---

## Phase 2 (next): Engine architecture, search quality, and memory safety (`v0.6.0`)

**Why this phase comes second:** With `engine/` and `cli/internal/check` in their final
locations, engine refactors and new constraint checks land once, in one language, against
a stable CLI surface.

**Goal:** Isolate the pure optimization domain inside `kuberina-engine`, make GA search
fast and well-scaled on affinity-heavy clusters, and give operators explicit OOM
protection.

- [ ] **Search speed and quality in `engine/`:**
  - *Indexed incremental fitness evaluation (`S-1`):* Convert affinity targets and spread
    groups to integer indices at load time and evaluate only what a mutation changes
    (`compute_fitness` under `1 ms` on MSC Irina, down from `12.3 ms`). Run before `B-2`
    so the current MSC Irina fitness baseline verifies zero regression to the last digit.
  - *Objective weights from term ranges:* Derive objective weights from the measured range
    of each term so fragmentation (currently `99.35%` of MSC Irina fitness) does not hide
    affinity violations (`0.30%`).
  - *Coordinated node-emptying operator:* Add a mutation that moves all Pods off a lightly
    loaded node in one step so Phase 2 can reduce active node count directly.
  - *Multi-restart (bet-and-run) driver:* Run multiple short independent seeds instead of
    one long plateau run (`docs/references/papers/ga-termination-criteria.md` §4, §7).
- [ ] **Hexagonal architecture and selectable Phase 2 optimizers in `engine/`
  ([RFC-0001](docs/explanation/rfc/0001-search-engines-and-transition-plans.md)):**
  - Separate the optimization core (Phase 0, FFD/BFD, Phase 2 search, CSP) from input and
    output adapters (YAML file readers and writers). This prepares `kuberina-engine` to
    accept a gRPC adapter in `v1.x` without changing domain code.
  - Put Phase 2 refinement behind a common optimizer interface and add **Simulated
    Annealing (SA)** as a selectable peer alongside the **Genetic Algorithm (GA)** (for
    example, choosing `ga`, `sa`, or `none`), building on `S-1` delta fitness evaluation.
    *(Two-tier node-pool grouping is parked in RFC-0001 unless large traces show a speed
    bottleneck after `S-1`.)*
- [ ] **Constraint completeness and gang benchmarks:**
  - *Standard Kubernetes topology keys (`K-2`):* Score `topology.kubernetes.io/zone` and
    `kubernetes.io/hostname` in `engine/` and report spread skew in `kuberina check`.
  - *Pod groups in MSC Irina (`B-2`):* Generate large, single-node, and unplaceable GPU
    gangs in `bench/gen_irina_testdata.py` and verify the all-or-nothing gang rule in
    `kuberina check` ([#9](https://github.com/AlexanderSlokov/kuberina/issues/9)).
- [ ] **Memory safety ([#28](https://github.com/AlexanderSlokov/kuberina/issues/28),
  [#29](https://github.com/AlexanderSlokov/kuberina/issues/29), `M-1` to `M-3`, `K-1`):**
  - Add `--pack-memory-by request | usage-p99 | usage-peak | limit`, add an optional
    `limits.ram` field in IR v1, and rename `observed` to `usage` with no alias.
  - Document that `--headroom` reserves capacity for cluster growth, autoscaling, and node
    loss, and does not prevent OOM kills.
  - Report the per-node sum of memory `limits` next to `allocatable` and mark overcommitted
    nodes in `blueprint.yaml` and `kuberina check`.
  - Report per-node difference between `requests` and `usage` in `kuberina check --html`.
- [ ] **Offline combinatorial solver baselines
  ([ADR-0004](docs/explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md),
  `B-4`):** Compare `kuberina-engine` (`none`, `sa`, `ga`) against two open-source
  `Google OR-Tools CP-SAT` offline baselines on identical Kuberina IR v1 snapshots, thread
  counts, and wall-clock budgets, verified independently by `kuberina check`:
  - *Symmetry-broken monolithic `CP-SAT`:* Exact integer oracle (`0%` gap) on 50-to-100-node
    Alibaba sub-clusters and empirical scaling boundary on full 1,213-node snapshots.
  - *`POP + CP-SAT` (Partitioned Optimization Problems, SOSP '21):* `k`-way partitioned
    parallel `CP-SAT` baseline measuring partition-boundary stranding on asymmetric GPU
    hardware and cross-node gang/spread splitting.
- [ ] **Additional production traces ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24)):**
  Evaluate Kuberina on Alibaba `cluster-trace-gpu-v2026`, then `cluster-trace-v2018`.

---

## Phase 3: Safe workload transition planning (`v0.7.0`)

**Why this phase comes before `v1.0.0`:** Transition planning introduces Day-2 re-planning
inputs and ordered rollout steps into Kuberina IR v1 and `kuberina`. Completing it in
`v0.7.0` settles the full IR v1 schema and CLI flags before clauses 3 and 4 of
[ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md) freeze at
`v1.0.0`, and avoids rewriting gRPC schemas or external platform adapters twice. Design
background: [RFC-0001](docs/explanation/rfc/0001-search-engines-and-transition-plans.md)
(detailed specification deferred until this phase starts).

**Goal:** Move a cluster from an active `Blueprint A` to a new `Blueprint B` with minimal
unnecessary Pod movement and verified intermediate rollout steps.

- [ ] **Disruption-aware re-planning:** Accept an active `blueprint.yaml` as optional input
  and penalize unnecessary workload relocations against placement gains.
- [ ] **Verified step-by-step transition plan:** Emit an ordered sequence of transition
  steps from `Blueprint A` to `Blueprint B` so every intermediate step obeys declared
  capacity, GPU device, gang, and availability rules, verified independently by
  `kuberina check`.
- [ ] **`BtrPlace` reconfiguration baseline and IEEE contingency
  ([ADR-0004](docs/explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md)):**
  Evaluate transition planning against `BtrPlace` for a dedicated Day-2 reconfiguration
  paper, while holding this milestone ready as a novelty contingency if IEEE peer review
  on the Day-1 placement paper requests Day-2 transition evidence.

---

## General Availability (`v1.0.0`)

**Goal:** Freeze the Kuberina IR v1 and `kuberina` CLI contracts once both Day-1 placement
and Day-2 transition planning are verified on Kubernetes.

- [ ] **Freeze IR v1 and CLI contract:** At `v1.0.0`, clauses 3 and 4 of
  [ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md) take full
  effect (additive-only changes in `v1`; breaking schema changes require `kuberina.io/v2`
  with a conversion path in `kuberina`).
- [ ] **Publish normative IR v1 JSON Schema:** Ship a machine-readable JSON Schema matching
  [`docs/references/ir-v1.md`](docs/references/ir-v1.md) for external producers and CI
  validators.

---

## Phase 4 (post-GA): Distributed solving and platform-agnostic targets (`v1.x`)

**Why this phase follows `v1.0.0` GA:** Streaming gRPC and non-Kubernetes adapters build
on the hexagonal ports in `kuberina-engine` (`v0.6.0`) and the frozen `v1.0.0` GA CLI and
IR v1 contracts. Sequencing ecosystem integrations after `v1.0.0` ensures that Protobuf
schemas and external platform adapters are written once against a stable specification.

**Goal:** Run heavy optimization away from expensive cloud nodes and support orchestrators
beyond Kubernetes.

- [ ] **gRPC and Protobuf transport:** Add a gRPC adapter between `kuberina` (`cli/`) and
  `kuberina-engine` (`engine/`) as an alternative to local YAML files (`kuberina solve`
  against a remote `kuberina-engine` endpoint).
- [ ] **Cloud-to-edge offloading:** Run lightweight `kuberina` CLI jobs in cloud CI or
  edge pipelines, send Kuberina IR over gRPC to on-premise `kuberina-engine` servers at
  zero cloud compute cost, and receive the verified `blueprint.yaml`.
- [ ] **Platform-agnostic `convert` and `render` targets:** Add frontend/backend adapters
  in `cli/` for Proxmox, HashiCorp Nomad, HPC schedulers (Slurm), and IoT edge fleets,
  while `kuberina-engine` continues to operate purely on Kuberina IR.
- [ ] **Optional native Helm, Kustomize, and cloud API readers:** Wait until operators ask
  for an alternative to the `helm template | kuberina convert -` pipe.

---

## Retired milestones

### Kalena interoperability (retired 2026-12-17)

Earlier versions of this roadmap included a milestone to connect Kuberina with Kalena. In
that earlier plan, Kalena operated as a runtime cluster resource manager (a "Borg-at-home"
system) that reclaimed unused capacity.

Kuberina no longer has a roadmap to integrate with Kalena. The Kalena project changed its
scope to a different task and no longer manages cluster capacity at runtime. The
reviewed-artifact rule stays in effect: Kuberina reads files, writes files, and does not
connect to a live cluster or start a new plan automatically.
