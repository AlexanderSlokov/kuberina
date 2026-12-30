# RFC-0001: Pluggable Phase 2 search algorithms, node-pool grouping, and workload transition plans

**Status:** Accepted — 2026-12-17, amended 2026-12-30 (initial draft 2026-11-06)
**Decider:** Founder (@AleksandrSlokov)
**Affects:** `ROADMAP.md` (`v0.6.0` and `v0.7.0`), `engine/` (Phase 2 optimizer architecture)

## Summary

This RFC examines three architectural questions for Kuberina and records the Founder's
decisions of 2026-12-17:

1. **Two-tier node-pool grouping (Master → Slot decomposition):** **Parked.** Grouping
   identical nodes into pools before assigning Pods to individual nodes is recorded as an
   unscheduled idea. Kuberina will reconsider it only if flat node indexing remains too
   slow on large traces after incremental delta fitness evaluation (`S-1`) ships.
1. **Pluggable Phase 2 search algorithms (Genetic Algorithm and Simulated Annealing):**
   **Accepted for `v0.6.0`.** Simulated Annealing (SA) joins the Genetic Algorithm (GA) as
   a peer Phase 2 optimization engine behind a common interface. Operators can select `ga`,
   `sa`, or `none` (Phase 1 only).
1. **Safe workload transition planning (`Blueprint A` → `Blueprint B`):** **Accepted for
   `v0.7.0` (amended 2026-12-30 from `v0.8.0`).** Calculating low-disruption re-plans and
   safe ordered rollout steps enters `ROADMAP.md` ahead of the `v1.0.0` GA schema freeze,
   while distributed gRPC solving and non-Kubernetes adapters move to `v1.x` post-GA.
   Detailed schema and CLI design wait until `v0.7.0` begins.

## Empirical context from the repository

1. **Phase 1 vs Phase 2 runtime and quality (`v0.4.0`):**
   - On the Alibaba `cluster-trace-gpu-v2023` 130%-overload benchmark (1,213 GPU nodes,
     6,212 GPUs, seeds 43 to 51; `2026-12-01-alibaba-overload-ceiling.md`), Phase 1 BFD
     alone places `97.45% ± 0.12%` of cluster GPUs in `0.61 ± 0.24` seconds. Adding Phase 2
     GA raises GPU allocation to `99.28% ± 0.04%` in `1,775.30 ± 83.25` seconds.
   - On the 620-node synthetic benchmark with capacity-safe moves (`7da3068`;
     `2026-11-08-ga-moves-within-capacity.md`), Phase 2 reduces active nodes from `540` to
     `527` and soft affinity violations from `1,017` to `566`.
1. **Why Phase 2 currently takes 15 to 30 minutes:**
   - Nearly all Phase 2 wall-clock time comes from recomputing full-cluster fitness from
     scratch on every candidate (`12.3 ms` per call with affinity at `096177e`, `3.57 ms`
     per call on Alibaba at `e5f520f`). Incremental delta evaluation (`S-1` in
     `BACKLOG.md`) reduces single-move scoring cost by more than an order of magnitude and
     is a prerequisite for any fast single-step search algorithm such as Simulated
     Annealing.
1. **Current repository structure (`solver/`, renaming to `engine/` under RFC-0002):**
   - `Blueprint.assignment` maps each Pod index directly to a node index (`usize`). There
     is no intermediate node-pool layer.
   - Per-card fractional GPU assignment (`decode_devices` in `gpu_devices.rs`) is already
     separated from Pod-to-node assignment.
   - Kuberina currently plans each snapshot from scratch. It has no input flag for an
     active blueprint, no relocation penalty in the objective function, and no
     `PodDisruptionBudget` fields in IR v1.

## Analysis and decisions

### Decision 1: Park two-tier node-pool grouping

**Analysis:** Two nodes with identical hardware capacity are equivalent only when both
nodes are empty. Once Pods run on them, per-card fractional GPU remainders (`gpuMilli`),
Pod anti-affinity pairs, and rack/zone spread counts differ from node to node. A coarse
first tier that assigns Pods to hardware pools without seeing per-card slack risks
producing worse placements than flat node assignment, while doubling solver complexity.
Furthermore, once `S-1` removes full-recompute overhead, flat node indexing is expected to
run fast on clusters of several thousand nodes.

**Founder decision (2026-12-17):** Park node-pool grouping. Do not add it to `ROADMAP.md`
or `BACKLOG.md`. Keep the analysis in this RFC in case extreme cluster sizes require
search-space reduction in the future.

---

### Decision 2: Add Simulated Annealing as a selectable peer to the Genetic Algorithm

**Analysis:** Under [ADR-0003](../adr/0003-ga-must-beat-the-walk.md), Phase 2 earned its
place on snapshot benchmarks, so the GA stays. However, combinatorial bin packing also maps
well to single-solution trajectory methods such as Simulated Annealing (SA), which avoid
crossover disruption and explore many fast capacity-safe moves once incremental delta
fitness (`S-1`) exists.

With the hexagonal refactor planned for `v0.6.0`, Phase 2 refinement can sit behind one
internal Rust trait (`Refiner` or `Phase2Optimizer`). Both GA and SA consume the Phase 1
seed and the same capacity-safe move operators.

**Founder decision (2026-12-17):** Do not replace GA with SA. Implement SA as an optional,
peer Phase 2 search algorithm alongside GA in `v0.6.0` (after `S-1` and the hexagonal
engine refactor). Let the user select which optimization engine to run (for example, `ga`,
`sa`, or `none`).

---

### Decision 3: Schedule workload transition planning (`Blueprint A` → `Blueprint B`) after API stabilization

**Problem statement:** When a cluster already runs `Blueprint A` and workloads change,
computing `Blueprint B` from scratch has two operational gaps:

1. **Unnecessary Pod relocations:** Without a relocation cost term, Phase 2 can move dozens
   of running Pods for a negligible fitness gain (for example, `43` Pods moved for a
   `9 × 10^-9` fitness improvement on seed 42 at `624db06`).
1. **Unsafe intermediate states during rollout:** Applying every updated `nodeAffinity` at
   once can exceed node capacity during rolling updates (`maxSurge`) or deadlock when Node 1
   and Node 2 must swap workloads while full (`--headroom` provides temporary buffer space
   to break cycles; see bin repacking scheduling in
   [Hermenier et al., CP 2011](https://www.doi.org/10.1007/978-3-642-23786-7_5) and
   [BtrPlace](https://github.com/btrplace/scheduler)).

**Kubernetes constraints to address when detailed design begins:**

- **Unit of rollout:** `kuberina render` pins `nodeAffinity` on workload declarations
  (`Deployment`, `StatefulSet`), not individual replica indices. Kubernetes Deployment
  rolling updates also bypass `PodDisruptionBudget` limits
  ([Kubernetes Disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/)).
  A transition plan must therefore choose clearly between declaration-level rollout steps
  and Pod-level eviction rules.
- **Verification boundary ([ADR-0001](../adr/0001-go-component-is-a-cli.md)):** Kuberina
  remains an offline CLI. A transition plan is a static file that operators review, and
  `kuberina check` verifies every intermediate step against declared capacity, GPU device,
  gang, and availability constraints. Live execution on a cluster remains outside this
  repository (in KIP or operator GitOps pipelines).

**Founder decision (2026-12-17, amended 2026-12-30):** Schedule safe workload transition
planning at `v0.7.0` so Day-2 re-planning and rollout verification settle before the
`v1.0.0` IR v1 and CLI contract freeze ([ADR-0002](../adr/0002-kuberina-ir-v1-stability-contract.md)),
and move distributed gRPC transport and non-Kubernetes platform adapters to `v1.x` after
GA. Defer detailed IR fields, CLI flags, and `BACKLOG.md` tasks until work on `v0.7.0`
starts.

## Related documents

- [ADR-0001: The Go component is a CLI, not an operator](../adr/0001-go-component-is-a-cli.md)
- [ADR-0002: Kuberina IR v1 stability contract](../adr/0002-kuberina-ir-v1-stability-contract.md)
- [ADR-0003: The genetic algorithm stays only if it beats the in-order walk](../adr/0003-ga-must-beat-the-walk.md)
- [RFC-0002: Unified Go CLI, Go verifier port, and ASD-STE100 naming](0002-unified-go-cli-and-ste-names.md)
