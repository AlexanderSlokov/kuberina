# ADR-0004 — Evaluate Kuberina against two OR-Tools CP-SAT offline baselines in v0.6.0 and reserve BtrPlace for v0.7.0

**Status:** Accepted — 2026-12-30
**Decider:** Founder (@AleksandrSlokov)
**Affects:** `ROADMAP.md` (`v0.6.0` and `v0.7.0`), `BACKLOG.md` (`B-4`, `P-3`), `bench/`,
`docs/references/PAPER.md`

## Context

In `v0.4.0` and `v0.5.0`, `docs/references/PAPER.md` compares Kuberina against three
online baselines (`FGD` from USENIX ATC '23, `Best-Fit`, and `Random`) on Alibaba
`cluster-trace-gpu-v2023` (`1,213` GPU nodes, `6,212` GPUs, `~10,820` Pods per seed) and
against the continuous linear-programming (LP) lower bound on MSC Irina (`620` nodes,
`2,714` Pods).

Comparing offline Kuberina against online `FGD` measures the value of *batch snapshot
foresight* over sequential Pod-by-Pod admission. However, an IEEE or systems conference
reviewer (IEEE TPDS, IEEE TCC, USENIX ATC, EuroSys) will also ask how Kuberina compares
against a state-of-the-art **offline combinatorial solver** given the exact same static
snapshot, CPU thread count, and wall-clock time budget:

1. **Empirical check of the monolithic solver boundary and optimality gap:** Section 3.3
   of `PAPER.md` calculates that a naive binary MIP formulation of one 130%-demand Alibaba
   snapshot requires more than `7.1 × 10^7` binary variables (`Pod × Node` plus
   `Pod × Card`), coupled by card-permutation symmetry across identical GPUs on 8-GPU
   servers. Reviewers expect empirical measurements of a modern symmetry-broken constraint
   solver — both on small sub-clusters (where an exact solver finds the true integer
   optimum and measures Kuberina's exact optimality gap) and on the full 1,213-node fleet
   (measuring presolve time, memory usage, and solution quality at timeout).
1. **Comparison against partitioned general-purpose solvers (`POP`, SOSP '21):** Even when
   a monolithic solver hits a scaling limit at `1,213` nodes, systems literature provides
   a well-known scaling technique: **Partitioned Optimization Problems (`POP`, Narayanan
   et al., SOSP '21)**, which randomly divides nodes and workloads into `k` smaller
   sub-problems (`k = 16` or `32`, ~38–75 nodes each) and solves them in parallel with a
   general-purpose solver. Reviewers will ask why operators need Kuberina's
   domain-specific `kuberina-engine` instead of `POP` on top of a general solver.

At the same time, Kuberina `v0.5.0` should not run this head-to-head time-budgeted match
before `v0.6.0` completes. While Phase 1 Device-Aware BFD finishes in `0.61 s`, Phase 2
GA in `v0.5.0` recomputes full-cluster fitness on every candidate (`3.57 ms` on Alibaba,
`12.3 ms` on MSC Irina) and lacks incremental delta scoring (`S-1`), selectable Simulated
Annealing (`SA`), range-normalized objective weights, coordinated node-emptying moves,
standard Kubernetes topology keys (`K-2`), and multi-Pod gang benchmarks (`B-2`). Those
items are scheduled in `v0.6.0`.

## Decision

1. **Adopt exactly two external offline solver baselines for the Day-1 placement paper,
   both built on open-source `Google OR-Tools CP-SAT` (`Apache-2.0`) and scheduled in
   `v0.6.0` (`B-4`):**
   - **Offline Baseline 1 — Symmetry-Broken Monolithic `OR-Tools CP-SAT`:** Formulate
     Kuberina IR v1 constraints (`8D` capacity, `nodeSelector`, taints, per-card
     `gpuDevices` / `gpuMilli` with card symmetry breaking, `groups` gangs, and soft
     affinity/spread objectives) directly in `CP-SAT`. Run with equal CPU threads and
     wall-clock budgets (`1 s`, `30 s`, `300 s`, `1,800 s`):
     - On **50-to-100-node sub-clusters** sampled from the Alibaba trace, use `CP-SAT` as
       an **exact integer oracle (`0%` gap)** to measure how close Kuberina comes to the
       true discrete optimum (tighter than the continuous LP relaxation bound).
     - On the **full 1,213-node Alibaba cluster** (and MSC Irina with gangs), record
       empirical presolve time, peak RAM, and objective trajectory to validate the
       combinatorial boundary in `PAPER.md` §3.3 with measured numbers.
   - **Offline Baseline 2 — `POP + CP-SAT` (Partitioned Optimization Problems, SOSP '21):**
     Partition the cluster and workload snapshot randomly into `k` balanced sub-problems
     (for example, `k = 16` and `k = 32`), solve sub-problems in parallel with `CP-SAT`,
     and run a residual pass over unplaced or leftover capacity. Use this baseline to
     measure *partition-boundary stranding* on asymmetric hardware fleets (`8-GPU` low-CPU
     servers mixed with `2-GPU` high-CPU servers, fractional `gpuMilli` Pods, and CPU-only
     blockers) and cross-node constraint splitting (`groups` gangs and `topologySpread`),
     where Kuberina's whole-cluster Device-Aware BFD + delta `SA`/`GA` + CPU-blocker trade
     operators preserve global visibility.
1. **Verify all baseline outputs through Kuberina IR v1 and `kuberina check`:** Implement
   both `CP-SAT` modes in one Python benchmark adapter under `bench/` (~250 lines) that
   reads the exact same `infra.yaml` and `workloads.yaml` documents, writes a valid
   `blueprint.yaml`, and passes independent verification via `bin/kuberina check`.
1. **Target the five-row evaluation matrix below for the `v0.6.0` IEEE paper update
   (`P-3`):**

   | Category | Method | Academic role in `PAPER.md` |
   |---|---|---|
   | 1. Online SOTA | `FGD` (USENIX ATC '23) + `Best-Fit` | Quantifies the gain of offline batch foresight over sequential online Pod scheduling |
   | 2. Offline Exact / CP | `OR-Tools CP-SAT` (monolithic, symmetry-broken) | Provides the true integer optimum (*Oracle*) on 50–100-node sub-clusters and empirical scaling limits at 1,213 nodes |
   | 3. Offline Scaled SOTA | `POP + CP-SAT` (SOSP '21) | Strongest general-purpose offline competitor at 1,200+ nodes; exposes partition-boundary stranding and gang splitting |
   | 4. Kuberina Phase 1 | `Device-Aware BFD / FFD` (`--optimizer none`, `< 1 s`) | Shows domain-specific heuristic placement reaching ~97.5% GPU allocation immediately without solver presolve |
   | 5. Kuberina Phase 1 + 2 | `Kuberina (SA / GA)` (`v0.6.0`) | Evaluates whole-cluster delta local/evolutionary search under identical CPU thread and wall-clock budgets, verified by `kuberina check` |

1. **Reserve `BtrPlace` (`btrplace/scheduler`) for `v0.7.0` transition planning — and as
   an IEEE peer-review novelty contingency:**
   - Keep `BtrPlace` out of the current Day-1 static snapshot placement paper so the
     manuscript retains one clear problem statement and a crisp five-row evaluation table.
   - Position `BtrPlace` as the primary external offline reconfiguration baseline for
     `v0.7.0` (*Safe workload transition planning*, `Blueprint A` → `Blueprint B`), which
     targets a dedicated follow-up paper.
   - **Contingency rule:** Because `ROADMAP.md` already places transition planning at
     `v0.7.0` (immediately after `v0.6.0`), if IEEE peer reviewers on the current paper
     request Day-2 reconfiguration or rollout-step novelty during revision, the `v0.7.0`
     transition-planning module and its `BtrPlace` comparison can be pulled into the
     revision as ready backup ammunition.

## Consequences

- **High academic rigor with compact engineering scope:** One `ortools` module in `bench/`
  produces both the exact small-scale oracle and the SOSP '21 partitioned large-scale
  competitor, fully reproducible via `uv run --with ortools` without commercial solver
  licenses.
- **Fair timing:** Running the match in `v0.6.0` (after `S-1` delta fitness, `SA`,
  coordinated node-emptying, range-normalized weights, `K-2`, and `B-2`) ensures
  `kuberina-engine` competes on equal algorithmic footing across `1 s` to `1,800 s`
  anytime curves.
- **Zero verifier bias:** Every `CP-SAT` and `POP + CP-SAT` placement is audited by the
  exact same `bin/kuberina check` binary as `kuberina-engine`.
- **Backup novelty path preserved:** Sequencing transition planning at `v0.7.0` gives a
  clean second paper against `BtrPlace`, while keeping a concrete fallback if IEEE
  reviewers demand Day-2 transition evidence earlier.

## Alternatives considered

- **Add `Timefold Solver` (Java, formerly OptaPlanner) as a third external baseline.**
  Rejected. In `v0.6.0`, `kuberina-engine` already compares `--optimizer none | sa | ga`
  internally on identical Rust data structures and move operators. Adding an external Java
  metaheuristic introduces confounding JVM garbage-collection and hyperparameter-tuning
  variables without answering a new research question beyond `SA` vs `GA` vs `CP-SAT`.
- **Use `Gurobi` (commercial MIP solver) instead of `OR-Tools CP-SAT`.** Rejected.
  `CP-SAT` combines SAT lazy clause generation, LP/MIP cuts, and Large Neighborhood Search
  (LNS), matching or outperforming pure MIP on discrete bin packing with logical
  constraints, while remaining 100% open-source (`Apache-2.0`) so any reviewer can
  reproduce every table without a commercial or academic license key.
- **Include `BtrPlace` (Choco CP) in the current Day-1 placement paper.** Deferred to
  `v0.7.0` (and held in reserve for IEEE revision contingency). On pure static Day-1
  packing at 10,820 Pods with per-card `gpuMilli`, Choco CP is dominated by `OR-Tools
  CP-SAT` and `POP + CP-SAT`. `BtrPlace`'s distinct strength is ordered VM/container
  reconfiguration (`Blueprint A` → `Blueprint B`), which belongs in `v0.7.0`.
- **Compare against `SAGE` (Z3 SMT / MILP) or runtime Kubernetes schedulers (`Volcano`,
  `Kueue`, `YuniKorn`).** Rejected as offline scale baselines. `SAGE` targets small static
  deployments and does not scale to 10,000-Pod fractional-GPU snapshots; `Volcano`,
  `Kueue`, and `YuniKorn` are online admission/queue schedulers rather than offline
  combinatorial snapshot optimizers.

## References

- `docs/references/PAPER.md` (§3.3 MIP variable bound, §5 MSC Irina, §6 Alibaba GPU trace)
- [RFC-0001: Pluggable Phase 2 search algorithms, node-pool grouping, and workload transition plans](../rfc/0001-search-engines-and-transition-plans.md)
- [ADR-0003: The genetic algorithm stays only if it beats the in-order walk](0003-ga-must-beat-the-walk.md)
- Deepak Narayanan et al., "Solving Large-Scale Granular Resource Allocation Problems
  Efficiently with POP," *ACM SOSP '21*, 2021.
- Lalith Suresh et al., "Building Scalable and Flexible Cluster Managers Using Declarative
  Programming (DCM)," *USENIX OSDI '20*, 2020.
- Fabien Hermenier et al., "Entropy / BtrPlace: Consolidation Manager for Virtual
  Machines," *CP 2011* / `https://github.com/btrplace/scheduler`.
