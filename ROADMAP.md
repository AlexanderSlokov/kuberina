# Kuberina Roadmap

This document gives the development path for Kuberina. The milestones follow their
technical prerequisites:

1. Shipped releases (`v0.3.0` and `v0.4.0`).
1. `v0.5.0`: Unify the user-facing Go CLI (`kuberina`), port verification to Go, isolate
   `kuberina-engine` (Rust), and establish ASD-STE100 names across all interfaces.
1. `v0.6.0`: Refactor `kuberina-engine` into hexagonal ports and adapters, add selectable
   Simulated Annealing alongside the Genetic Algorithm, improve search speed and objective
   scaling, add memory-packing safety, and run later production traces.
1. `v0.7.0`: Add remote gRPC solving and non-Kubernetes adapters on top of the hexagonal
   engine ports and the unified Go CLI.
1. `v0.8.0`: Add safe workload transition planning (`Blueprint A` → `Blueprint B`) once the
   general CLI and IR interfaces are stable.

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

---

## Phase 1 (next): Unified Go CLI, Go verifier, and ASD-STE100 names (`v0.5.0`)

**Why this phase comes first:** Every later feature touches the CLI, the verifier, or the
directory paths (`cli/` and `engine/`). Completing this phase first prevents writing new
checks into the Python `inspector/` before its removal and prevents directory-rename
conflicts during engine or gRPC work.

**Goal:** Make one Go binary (`kuberina`) the single user-facing CLI for Kuberina. Keep
the Rust binary (`kuberina-engine`) strictly as an optimization engine that reads Kuberina
IR and writes `blueprint.yaml`. Design specification:
[RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) (accepted;
supersedes [#30](https://github.com/AlexanderSlokov/kuberina/issues/30)).

- [x] **Isolate benchmark helpers (`B-3`):** Move `alibaba-tune-sequence` from the CLI
  module into `bench/alibaba/`.
- [x] **Rename and clean `kuberina-engine` (`E-1`):** Rename `solver/` to `engine/`, remove
  the `plan` subcommand, add `--out` (default `blueprint.yaml`), and rewrite all CLI
  output, `--help` text, docstrings, and YAML banners to concise Terraform-style
  ASD-STE100 with automatic TTY ANSI color and `--no-color` (`NO_COLOR`) support.
- [ ] **Port verification and HTML reports to Go (`C-1` to `C-4`):** Rename `forge/` to
  `cli/`, extend `cli/internal/ir` for omitted unconstrained capacities and `arrival`,
  implement independent verification in `cli/internal/check`, prove parity across MSC
  Irina and all 36 recorded Alibaba blueprints, and delete Python `inspector/`.
- [ ] **Expose the four ASD-STE100 commands (`C-1`, `C-5`, `D-5`):** `kuberina convert`,
  `kuberina solve` (which invokes `kuberina-engine` and runs `check` automatically),
  `kuberina check` (with optional `--html`), and `kuberina render`, sharing Terraform-style
  terminal formatting and `--no-color`.

---

## Phase 2: Engine architecture, search quality, and memory safety (`v0.6.0`)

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
    accept a gRPC adapter in `v0.7.0` without changing domain code.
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
- [ ] **Additional production traces ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24)):**
  Evaluate Kuberina on Alibaba `cluster-trace-gpu-v2026`, then `cluster-trace-v2018`.

---

## Phase 3: Distributed solving and platform-agnostic targets (`v0.7.0`)

**Why this phase comes third:** Streaming gRPC builds directly on `kuberina solve`
(`v0.5.0`) and the hexagonal ports in `kuberina-engine` (`v0.6.0`). Non-Kubernetes targets
plug into `kuberina convert` and `kuberina render` without changing Kuberina IR or
`kuberina-engine`.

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

## Phase 4: Safe workload transition planning (`v0.8.0`)

**Why this phase waits until `v0.8.0`:** Transition planning extends the CLI and IR after
the core `kuberina` / `kuberina-engine` interfaces (`v0.5.0`–`v0.7.0`) are stable. Design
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

---

## Stabilization toward `v1.0.0`

- [ ] **Freeze IR v1 and CLI contract:** At `v1.0.0`, clauses 3 and 4 of
  [ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md) take full
  effect (additive-only changes in `v1`; breaking schema changes require `kuberina.io/v2`
  with a conversion path in `kuberina`).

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
