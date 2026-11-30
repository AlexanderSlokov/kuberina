# Plan — Kuberina on Alibaba `cluster-trace-gpu-v2023`

**Issue:** [#24](https://github.com/AlexanderSlokov/kuberina/issues/24) ·
**ROADMAP:** Phase 2 (v0.4.0), *External validation on production traces* ·
**Written at:** commit `7e5609f`, 2026-10-30 ·
**Survey for this plan:** `docs/references/sessions/2026-10-30-alibaba-gpu-trace-profile.md`

This plan tells how to run Kuberina on the production cluster data of Alibaba. It also
tells how to report the meaning of the results next to the published results of the
Alibaba team. Each figure that goes into `PAPER.md` must first be in a session record in
`docs/references/sessions/`. The session record gives the commit and the command that
made the figure.

## Progress

Updated 2026-11-29, after decision 20. Each completed stage has a session record:

| Stage | Status | Record |
|---|---|---|
| 1. Calibrate the referee | Done | `docs/references/sessions/2026-10-31-fgd-simulator-calibration.md` |
| 2. Trace adapter | Done | `docs/references/sessions/2026-11-01-alibaba-trace-adapter.md` |
| 3. GPU model for each device (G1) | Done | `docs/references/sessions/2026-11-01-per-device-gpu.md` |
| 4. Admission (G2, G3) | Done | `docs/references/sessions/2026-11-01-admission.md` |
| S-2. Objective weights on this instance | Done | `docs/references/sessions/2026-11-03-objective-weights.md` |
| 5. Scale check | Done | `docs/references/sessions/2026-11-03-alibaba-scale-check.md` |
| 5a. Solver changes from decisions 12 to 14 | Done (decision 14 superseded by decision 18) | `docs/references/sessions/2026-11-08-ga-moves-within-capacity.md`, `2026-11-27-free-admission-from-walk.md`; evidence: `2026-11-06-free-ga-moves.md` |
| 5b. Snapshot packing, CPU-only swap, GPU objective, and capacity crossover (decisions 18 and 19) | Done (`006b1ab`) | `solver/src/device_bfd.rs`, `solver/src/ga_crossover.rs` |
| 6. Consolidation (E1-C) and 130% overload ceiling (E2-O, seeds 43 to 51; decision 20) | E1-C done; E2-O seeds 42–48 done, seeds 49–51 queued (`X-15`) | `docs/references/sessions/2026-11-29-alibaba-node-consolidation.md`, `docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/` |
| 6a. Arrival-order cross-check and GA verdict, seed 42 | Done. Kept on record. | `docs/references/sessions/2026-11-27-e1-cross-check-phase1.md`, `2026-11-28-e1-cross-check-ga.md` |
| 7. Paper section | Waits for stage 6 | — |

S-2 fixed the weights on 2026-11-03. During the work on the weights, one run on the
trace continued past its planned stop. Its record tells what it showed. Its record also
tells that nobody tuned a value after it.

## Purpose and rules

Before this plan, all results of Kuberina came from MSC Irina. The generator of Kuberina
made that cluster. The Alibaba trace gives a problem that nobody in this project designed:
the node inventory, the Pods and their requests, and the constraints of a production GPU
cluster. This plan runs Kuberina on that problem. It tells the meaning of the result next
to the figures of FGD on the same data.

Kuberina plans a full snapshot in one run, before deployment (`README.md`). Thus, the
comparison is: the plan of Kuberina for the full snapshot of a seed, against the
published allocation of FGD for the same seed. FGD placed the same Pods one at a time,
as they arrived.

The comparison is an observation. These are its rules:

- **Report the results of Kuberina as they are.** Report a result below FGD in the same
  form and with the same prominence as a result above FGD.
- **Capabilities that the data needs are in scope.** The trace has fractional GPU
  requests. Its demand is more than the capacity. Thus, Kuberina gets a GPU model for
  each device (Stage 3) and admission (Stage 4). Without them, Kuberina cannot represent
  the problem.
- **Tuning against the comparison is out of scope.** The fitness weights and the GA
  settings come from measurements of the problem, for example the ranges of the
  objective terms. Record their derivation. Fix them before the first run of Kuberina
  on the trace. The protocol in §4 is fixed with them.
- **Give the meaning of each figure with the figure.** Kuberina plans offline, and FGD
  schedules online. Thus, each comparison in §4 names the advantage of each side.

---

## 1. What the paper can say

When the plan is complete, `PAPER.md` gets one evaluation section with evidence:

1. **The referee is calibrated.** We ran the simulator of the FGD authors. It gave
   their published FGD figure on the default trace, in a stated tolerance.
1. **The result of Kuberina on the snapshot.** Kuberina gets all Pods of the 130% set at
   the same time. It selects which Pods to place, and it plans them in one run. It plans
   each cluster before deployment in the same way. We report its GPU allocation for each
   seed next to the published FGD allocation for the same seed. The mean of the
   published FGD figures is 95.39%. Kuberina sees all Pods before it decides. FGD sees
   one Pod at a time. The label on the figure says this. The result of a heuristic is a
   lower bound on what the snapshot permits. Thus, the paper does not call it a ceiling.
   The only upper bound in this plan is the trivial bound, min(100%, demand).
1. **The cost.** We report the wall clock of each run and the latency of each decision of
   the simulator. If a solve takes minutes, the paper says that Kuberina cannot replace
   `kube-scheduler`.

If a result is against Kuberina, report it in the same way as a result for Kuberina.

---

## 2. Facts for this plan

These facts come from the trace profile and from the source code of the simulator:

| Fact | Value | Source |
|---|---|---|
| Nodes that the simulator uses | 1,213 GPU nodes, 6,212 GPUs | `data/prepare_input.sh` copies only `openb_node_list_gpu_node.yaml`. The 310 nodes with CPU only are **not** in the benchmark cluster. |
| Default Pod list | 8,152 Pods. The total GPU demand is 98.0% of the capacity. | Trace profile |
| Pods with a fractional GPU | 3,078 of 7,064 GPU Pods | Trace profile |
| Pods with more than one GPU | 75. Each needs full devices on one node. | Trace profile |
| GPU-type constraints in `default` | None | Trace profile |
| How the Pod set gets to 130% | `tuneUpPods` (`pkg/simulator/simulator.go:1121`) selects Pods at random from the original list, with replacement. `-tuneseed` is the seed. It stops before the GPU demand is more than 1.3 times the capacity. With `--shuffle-pod=true`, it then shuffles the sequence. | Source code |
| Sequence of scheduling | One Pod at a time. The log line is `[i] attempt to create pod(<name>)`. A failure has the log line `failed to schedule pod`. | `SchedulePods`, `simulator.go:312` |
| Published KPI | GPU allocation ratio against the arrived GPU demand, at 0% to 130% | `experiments/analysis/expected_results/analysis_allo_discrete.csv` |
| Published FGD at 130%, default, seeds 42 to 51 | 95.39% (Best-Fit 93.08%, Random 87.47%) | Same file, mean |

The simulator uses the Go `math/rand` generator for its random numbers. A new
implementation of that generator in a different language has a high risk of errors. Thus,
the plan **reads the Pod set from the log of the simulator** (§4, Stage 2). The log names
each Pod in its sequence. The name of a cloned Pod gives its source row.

---

## 3. Gaps in Kuberina before this plan

Stages 3 to 5 exist because of these three gaps. Each gap is stated as the failure that
it causes.

**G1 — GPU is one number for each node.** `ResourceVector::fits`
(`solver/src/model.rs:99`) compares the total GPU. It accepts a Pod of 0.5 GPU on a node
with eight devices that are each 60% used. That placement is not possible on the real
node. The inspector also accepts it, because it adds the GPU in the same way
(`inspector/inspector.py:138`).

**G2 — Each Pod gets a node.** `Blueprint::assignment` is a `Vec<usize>` with one node
for each Pod. When no node fits, `ffd_warmstart` uses a node that overflows
(`solver/src/phase1_ffd.rs:172`). At 130% demand, each run ends with `feasible: false`.

**G3 — The objective gives no value to admission.** The fitness function
(`solver/src/fitness.rs`) decreases active nodes, fragmentation, affinity violations,
variance, and spread. After the G2 correction, the optimizer can get a better score if it
leaves GPU Pods unplaced, because an empty node costs less. The fitness needs a term for
the placed GPU demand. Its weight must be larger than the weight of the node-count term.

---

## 4. Stages

The sequence of the stages follows their dependencies. Each stage ends with a condition
that you can check. A stage that makes measurements ends with a session record.

### Stage 1 — Calibrate the referee

Build the simulator (`go mod vendor && make`) at a recorded upstream commit. Alternatively,
use the image of the authors, `qzweng/kubernetes-scheduler-simulator:atc23`. Run three
cells from `expected_run_scripts_0511.sh`: `default` × {FGD, Best-Fit, Random} × seed 42.

- Record the upstream SHAs of `clusterdata` and of the simulator. The trace-profile
  session record does not have them.
- In the logs, find if the simulator handles a Pod in `default` as a *deletion*.
  `SchedulePods` deletes the Pods that have a deletion-time annotation. If deletions
  occur, the benchmark is not only arrivals, and §5 must model departures.
- Check that the logged Pod sequence is the same for all policies of the same seed. If it
  is not the same, each policy got a different workload. Then compare each policy
  separately.

**Done when:** Our seed-42 FGD allocation at 130% is within ±0.5 percentage points of the
published seed-42 value. The session record gives the difference. If the difference is
larger, stop. Find the cause before you continue. A referee that we cannot reproduce
cannot judge a result.

**Cost:** Approximately 10 minutes for each cell on 2 vCPU, from the README of the
simulator.

### Stage 2 — Trace adapter (`bench/alibaba/`)

The adapter reads the trace CSV files and one or more simulator logs. It writes Kuberina
IR:

- `infra.yaml`: One node for each row of `openb_node_list_gpu_node.csv`. `cpu_milli`
  becomes cores, and `memory_mib` becomes GiB. The GPU model is a label. The devices
  follow G1 and Stage 3. Throughput and storage are not in the file. IR v1 reads them as
  unconstrained.
- `workloads.yaml`: One declaration for each Pod, in the sequence of the log, with an
  explicit arrival index. Each `-tuned-<i>` clone gets the values of its source row.
- `sequence.csv`: The arrival index, the Pod name, the GPU milli, and, for each policy
  log, the node of that Pod.

**Done when:** The total GPU demand in `workloads.yaml` is the same as the arrived GPU
milli in the log of the simulator. The tests of the adapter use a fixture log of
approximately twelve lines. They use no network and no simulator run.

### Stage 3 — GPU model for each device (closes G1)

- **IR:** Add an optional `gpuDevices` field on a node (the device count and the milli of
  each device). Add an optional `gpuMilli` field on a request. The two fields are
  additive under ADR-0002. When they are absent, the scalar `gpu` operates as before.
  Specify the fields in `docs/references/ir-v1.md` before you write code.
- **Solver:** Keep the genome as one node for each Pod. Device feasibility is a decode
  on each node. For the Pods on a node, pack the fractional requests onto devices by
  best fit. Give each request for more than one GPU full free devices. A node is
  feasible only if that decode is successful. The GA operators do not change. Only
  `fits`, the load records, and the overflow and fragmentation terms change.
- **Inspector:** Check device feasibility with its own implementation. Thus, its verdict
  is an independent check on the solver.
- **Forge:** The device binding is only for the feasibility check of the planner.
  `kuberina-forge out` continues to put Pods on nodes. On a real cluster, the GPU-sharing
  device plugin selects the device.

**Done when:** A fixture with eight devices that are each 60% used does not accept a Pod
of 0.5 GPU, in the solver *and* in the inspector. The MSC Irina benchmark gives its
committed FFD seed fitness to the last digit.

### Stage 4 — Admission (closes G2 and G3)

- **Model:** An assignment value that means *unplaced*. With admission, FFD marks a Pod
  that fits on no node as unplaced.
- **Objective:** A term for the unplaced GPU demand. Its weight makes sure that one more
  placed GPU Pod is always better than one less active node. Derive the weight from the
  ranges of the two terms on this instance. Record the derivation, as for
  `min_relative_improvement` (#20).
- **Blueprint:** An additive `unplaced:` list and a `metadata.unplaced` count. A
  blueprint that leaves Pods unplaced, but breaches no capacity, is `feasible: true`.
- **Admission mode:** `--admission in-order` admits Pods by arrival index. It can move
  each Pod that it admitted before. `--admission free` can select any subset. Without
  the flag, the behavior does not change.

**Done when:** A fixture at 130% demand gives a feasible blueprint with an `unplaced` list
that is not empty. With `in-order`, no Pod is unplaced while a Pod that arrived later is
placed in its position.

### Stage 5 — Scale check

MSC Irina (2,714 Pods, 620 nodes) takes 185 s at `24ffc52`. The tuned default set has
approximately 10,800 Pods on 1,213 nodes. Run one solve of the full tuned set for seed 42.
Record the wall clock and the memory before you start the experiments.

**Done when:** A session record gives the measured cost of one solve. Then calculate §6
again from that number.

### Stage 5a — Solver changes from decisions 12 to 14

The seed-42 runs of Stage 5 and the probe in
`docs/references/sessions/2026-11-06-free-ga-moves.md` showed three problems:

- The blind moves of the GA fail on a cluster that is almost full.
- Free admission ends behind the walk.
- The walk is better than Best-Fit because of its repair.

Decisions 12 to 14 correct these problems. `BACKLOG.md` had each task:

- **X-8.** The place, move, and swap operators select only targets where the Pod fits.
  The initial population starts without a breach. The weights and the GA settings do
  not change. On the seed-42 walk and FFD seed, no unplaced Pod fits on a node. Thus,
  the place move does nothing until a trade or an unplace makes space. This change stops
  blind moves that cause the solver to discard a child. It does not promise a gain.
  Uniform crossover also breaches capacity, in 135 to 160 of 300 trials. It is not in
  the scope of the decision. X-8 reports its breach rate after the change, and the
  maintainer decides about it.
- **X-9.** A solver flag runs the in-order walk without its depth-1 repair.
- **X-10.** Free admission starts from the walk.

**Done when:** The three tasks are complete. The Stage 5 solves run again, so that §6
gives the cost of the changed solver.

### Stage 5b — Snapshot packing and overload operators (decisions 18 and 19)

An audit on 2026-11-29 found three defects in the Stage 5a configuration:

1. `--admission free` read `arrival` and started from the in-order walk. Real manifests
   from `kuberina-forge in` have no `arrival`, so they fell back to FFD at 93.05% GPU.
1. `ffd_with_admission` placed CPU-only Pods ahead of fractional-GPU Pods on GPU nodes,
   and `trade_random_gpu_pod` filtered out `gpu == 0` Pods. Thus, 1,428 CPU-only Pods
   occupied 25,372 CPU cores on GPU nodes and could not be traded out.
1. `unplaced_term` valued any Pod at `0.05` GPU, trading GPU allocation for Pod count,
   and `uniform_crossover` breached capacity on half of its trials.

Stage 5b fixes all three before Stage 6 runs. MSC Irina FFD seed fitness stays identical
to the last digit.

### Stage 6 — Two complementary snapshot experiments (decision 20)

Kuberina is an offline pre-deployment planner. Stage 6 evaluates two distinct questions:

| ID | Question | Input data | Compared against | Metrics |
|---|---|---|---|---|
| **Experiment 1** (Consolidation) | How many GPU servers can Kuberina free when 100% of Pods are placed (`unplaced = 0`, matching `kuberina-forge out`)? | Arrival prefixes at 60%, 70%, 80%, and 90% GPU capacity on seeds 42 to 45, with `arrival` ignored by Kuberina | FGD, Best-Fit, and Random on the exact same Pod sets | Active nodes (`unplaced = 0` verified by the inspector), nodes freed vs FGD and Best-Fit, stranded GPU, and wall clock |
| **Experiment 2** (130% Overload Ceiling) | What capacity ceiling does offline selection reach at 130% demand, and what does the GA add over Phase 1? | Full 130% snapshots on **independent test seeds 43 to 51** (seed 42 isolated as calibration seed) | Three columns: (1) published FGD online, (2) Kuberina Phase 1 offline BFD (`--no-ga`), and (3) Kuberina Phase 1 + Phase 2 GA (without reading `arrival`) | GPU allocation % per seed, mean ± standard deviation over seeds 43 to 51, Pods placed, inspector verdict, and wall clock |

The published FGD allocations at 130% for each seed come from
`experiments/analysis/expected_results/analysis_allo_discrete.csv` in the simulator
repository:

| Seed | 42 (cal.) | 43 | 44 | 45 | 46 | 47 | 48 | 49 | 50 | 51 |
|---|---|---|---|---|---|---|---|---|---|---|
| FGD, % | 95.29 | 95.32 | 95.44 | 95.48 | 95.49 | 95.27 | 95.37 | 95.47 | 95.35 | 95.43 |

**Snapshots.** A standalone Go tool reproduces the simulator's `tuneUpPods` and
`rand.Shuffle` sequence (`GODEBUG=randseednop=0`). It is verified Pod-for-Pod against
all 43,335 logged arrivals of seeds 42 to 45 before generating seeds 46 to 51.

**Done when:** Session records cover Experiment 1 and Experiment 2, with all blueprints
verified by `inspector/inspector.py` and raw output in
`docs/plans/benchmarks/alibaba-gpu-v2023/`.

### Stage 7 — Paper section

Write it only from the session records of Stages 1 to 6, after they are merged. It
reports E3 as the comparison. The sentence that gives the number also gives the
information advantage of Kuberina. It reports E4 without softer words. As `AGENTS.md`
says, if a claim in the paper does not agree with a record, the claim is incorrect.

---

## 5. Threats to validity

The plan states these threats now. Thus, the paper does not find them later.

- **Offline against online.** E3 measures a different problem from the problem of FGD.
  Kuberina sees the full snapshot before it places a Pod. FGD places each Pod and does
  not know the next Pod. This is how Kuberina works. The difference between the two
  figures includes the value of that knowledge.
- **Changes after the results.** Decisions 12 to 14 came after the first runs of Kuberina
  on seed 42. This is not the rule that the protocol is fixed first. They change how the
  GA searches, what E1 reports, and where E3 starts. They do not change the weights or
  the GA settings. Decision 15 came after the seed-42 results showed these figures:
    - In arrival sequence, Kuberina was behind FGD: 94.42% with repair and 92.30%
      without repair, against 95.29%.
    - On the snapshot, Kuberina was ahead of FGD: 96.24%.

  The reason for decision 15 is how Kuberina plans, as `README.md` states. The paper
  states each of these decisions and its date. The earlier results stay in the session
  records.
- **Departures.** Resolved on 2026-10-31: `data/pod_csv_to_yaml.py` writes no
  deletion-time annotation (lines 119 and 120 are comments). Thus, the benchmark has only
  arrivals, and the snapshot at 130% is the full set of arrived Pods.
- **Tuned clones.** At 130%, approximately one quarter of the Pods are copies of real
  Pods. A packer that gets an advantage from identical items gets an advantage here. The
  advantage comes from how the benchmark is made. Production clusters can show less of
  it.
- **Dimensions that the simulator does not model.** The simulator models CPU, memory,
  and GPU. Here, the storage, disk, and network dimensions of Kuberina have no
  constraints. Thus, this benchmark does not test the 8-dimensional model of Kuberina.
  The paper uses this benchmark only for CPU, memory, and GPU.
- **Heuristic.** The GA of Kuberina is stochastic. Each seed is a pair: the trace seed
  and the solver seed. Record the two seeds. The solver seed does not change between
  trace seeds.

---

## 6. Budget

Stage 5 measured one solve on seed 42 at `e5f520f`
(`docs/references/sessions/2026-11-03-alibaba-scale-check.md`). For ten seeds, multiply
that cost. Different seeds can have a different cost. Stage 5a changed the GA and the
start of E3. Thus, the E3 row below comes from Stage 5a.

| Item | Cost |
|---|---|
| Stage 1, 3 cells | Approximately 30 min on 2 vCPU |
| Stage 1, all 6 policies × 10 seeds, if the published values do not reproduce | Approximately 10 h at the rate of the README, in parallel if possible |
| E3, one free-admission solve | 2,102 s for each seed on 4 vCPU at `d7521ee`, no early stop. Approximately 5.3 h for seeds 43 to 51. |
| Inspector, for each blueprint | 20.46 s for the free-admission blueprint of seed 42 at `d7521ee` |
| Simulator, six FGD cells for the snapshots of seeds 46 to 51 | Approximately 47 min for each pair of cells on 4 vCPU (`x6-simulator/cells_seeds43-51.time`). Approximately 2.3 h. |

---

## 7. After the default trace

Issue #24 sets this sequence. No item starts before Stage 7:

1. The `gpuspec*` variants. A GPU-type constraint is an OR of models
   (`V100M16|V100M32`). The `nodeSelector` of IR v1 accepts only equality. Thus, these
   variants need a selector extension. That extension is a different ROADMAP item.
1. `cluster-trace-gpu-v2026`, after a study of its schema. If it has records for each
   Pod, replay them. If it has only aggregate tables, make a synthetic generator that
   agrees with them.
1. The container metadata of `cluster-trace-v2018`, as the first real input for the
   `observed` block (K-1).

## 8. Decisions

The maintainer made these decisions on 2026-10-31:

1. **E1 is the headline comparison.** Decision 15 replaces this decision.
1. **The external simulator is built and runs on the workstation of the maintainer.**
   That workstation also makes the benchmark records of Kuberina.
1. **Stages 3 and 4 are part of Phase 2 (v0.4.0).** The IR fields that they add are
   additive under ADR-0002. They come after v0.3.0 fixes the v1 surface.

The maintainer made these decisions on 2026-11-01, for Stage 4:

4. **In-order admission means "skip and continue".** Pod *i* is admitted only if the
   Pods admitted before it, together with *i*, can be packed. Kuberina can move Pods
   that it admitted before. A rejected Pod stays rejected. This is the rule of FGD, with
   re-planning. E2 measured it.
5. **Arrival sequence is an IR field:** an optional `arrival` on a declaration.
6. **`kuberina-forge out` does not accept a blueprint with unplaced Pods.** Admission is
   for the benchmark. To apply a partial plan to a cluster is out of scope.

The maintainer made these decisions on 2026-11-02, for S-2 and Stage 6:

7. **Fragmentation counts the milli-GPU that is stranded on devices.** It is in the
   fitness term and in the node selection of the in-order walk. The two affect what
   later Pods can use. E1 and E2 used the walk, and E3 starts from the walk.
8. **The charge for an unplaced Pod keeps its dominance formula:**
   `W × (1 + gpu / g_min)`, with `W = 2 × (w_node + w_frag × C_max)`. Thus, to place a
   Pod is always better than to free a node. S-2 calculates `C_max` and `g_min` on the
   instance and records the derivation. On seed 42, `g_min` is 50 milli-GPU. Thus, one
   GPU of unplaced demand costs 20 times the charge for one Pod.
9. **Free admission gets a swap operator.** It removes one placed Pod and places several
   unplaced Pods in one move. `UNPLACE_SHARE` stays 0.2. It is recorded as not tuned.
10. **One in-order walk for each seed measures E1.** The binary search runs only on seed
    42, as a cross-check (ADR-0003). Decision 15 replaces this decision.
11. **The GA must be better than the walk.** If the seed-42 cross-check finds no later
    boundary with the GA than the first rejection of the walk, the GA is planned for
    deprecation, sunset, and removal (ADR-0003). Decision 17 replaces this decision.

The maintainer made these decisions on 2026-11-07, after the seed-42 runs of Stage 5 and
the probe in `docs/references/sessions/2026-11-06-free-ga-moves.md`:

12. **Repair the moves of the GA before E3 and before the GA verdict.** Place, move, and
    swap select targets where the Pod fits. The initial population starts without a
    breach. The weights and the GA settings do not change. ADR-0003 needs a GA with moves
    that operate correctly before it judges the GA.
13. **E1 reports the walk with and without repair.** The walk without repair is compared
    with FGD, because the two do not move a placed Pod. The walk with repair shows the
    value of moving one admitted Pod. Decision 15 replaces this decision.
14. **E3 starts from the walk.** Elitism makes sure that the result does not end behind
    its start. The result is reported as the best result found.

The Founder made these decisions on 2026-11-28, after the seed-42 results of E1, E2, E3,
and the E1 cross-check:

15. **Kuberina operates on the snapshot.** Kuberina plans a full snapshot in one run
    before deployment. It is not an online scheduler (`README.md`). E3 is the headline.
    E1, E2, and the E1 cross-check are removed from #24. Their seed-42 results stay in
    their records. The GA verdict came from a measurement in arrival sequence. Decision
    17 settles it.
16. **The FGD figures come from the published file.** The simulator runs only to make
    the snapshots that are missing: one FGD cell for each of seeds 46 to 51.
17. **The GA stays.** In arrival sequence, the GA lost the seed-42 cross-check. Decision
    15 removes that cross-check. On the snapshot, the GA increased the seed-42 allocation
    from 94.42% to 96.24%. ADR-0003 records this decision in its amendment of
    2026-11-28.

The Founder made these decisions on 2026-11-29, after an independent audit of the
Stage 5a solver and the `x6` protocol:

18. **Free admission does not read `arrival`.** Supersedes decision 14. `--admission free`
    starts from Kuberina's own device-aware BFD placement so that manifests without
    `arrival` plan identically to benchmark inputs.
19. **Fix CPU-only blocking, GPU objective alignment, and crossover breaches.** Phase 1
    places GPU Pods before CPU-only Pods on GPU-device clusters, `trade_random_gpu_pod`
    may evict CPU-only Pods on GPU nodes, unplaced weights prioritize GPU capacity over
    zero-GPU Pod count, and crossover keeps offspring within node capacity.
20. **Report two experiments and isolate seed 42.** Experiment 1 measures pre-deployment
    node consolidation at 60%, 70%, 80%, and 90% GPU demand (`unplaced = 0`) against
    FGD, Best-Fit, and Random. Experiment 2 measures the 130% overload capacity ceiling
    on independent test seeds 43 to 51 (with seed 42 isolated as the calibration seed),
    reporting FGD online, Kuberina Phase 1 BFD, and Kuberina Phase 1 + GA side by side.
