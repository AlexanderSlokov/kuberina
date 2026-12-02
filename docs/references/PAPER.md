# Kuberina: Maritime Stowage-Inspired Combinatorial Optimization for Pre-deployment Scheduling in Heterogeneous Kubernetes Clusters

> **Authors:** _Dinh Tan Dung (ORCID: https://orcid.org/0009-0003-1374-7525)_
>
> **Affiliation:** _Independent Researcher, Ho Chi Minh City, Vietnam_
>
> **Date:** _1st December 2026_

---

## Abstract

The default Kubernetes scheduler (`kube-scheduler`) makes placement decisions in milliseconds on a first-come, first-served basis. On heterogeneous clusters with discrete GPUs, memory-optimized nodes, and high-throughput storage, online Pod-by-Pod placement causes severe multi-resource fragmentation. Existing extensions such as Volcano, Kueue, YuniKorn, and GKE Autopilot manage runtime queues or vertical scaling, but they do not solve the combinatorial packing problem before deployment.

We present **Kuberina**, an offline pre-deployment planning system that models Kubernetes placement as a Multi-Dimensional Bin Packing Problem (MDBP) through a structural isomorphism with the maritime Container Stowage Planning Problem (CSPP). Kuberina separates cluster translation from mathematical optimization through a closed, versioned intermediate representation (**Kuberina IR v1**): `kuberina-forge` translates Kubernetes manifests into IR v1 and links verified blueprints back onto manifests via required `nodeAffinity`, while `kuberina-solver` executes a tightly coupled pipeline of (0) DaemonSet ballast pre-deduction, (1) scale-invariant First-Fit Decreasing (FFD) or device-aware Best-Fit Decreasing (BFD) initialization, and (2) Genetic Algorithm (GA) optimization with capacity-safe crossover, forward-checked mutations, and gang repair.

We evaluate Kuberina on two benchmarks, with every blueprint checked independently by an external validator (`inspector/inspector.py`) that shares no code with the solver:

1. **Synthetic 8-dimensional benchmark (MSC Irina: 620 nodes, 2,714 Pods, 29 declaration-level affinity and anti-affinity rules):** Kuberina places 100% of Pods with zero hard-constraint violations across all eight dimensions ($p < 10^{-4}$ against 10,000 selector-aware random trials). Under full packing (`disk_write` binding at 56.8%), it consolidates onto 540 of 620 nodes with early stopping ($\alpha = 1.53$ against LP lower bound 353, 964 soft affinity violations, 864.7 s) and 527 of 620 nodes with capacity-safe GA mutations (566 soft affinity violations, 2,727.0 s). With a 20% runtime reserve (`--headroom 20`), it uses 615 of 620 nodes ($\alpha = 1.39$ against reserved lower bound 441, 960 soft affinity violations, 1,097.1 s).
2. **Production GPU trace (Alibaba `cluster-trace-gpu-v2023`: 1,213 GPU servers, 6,212 GPUs, fractional `gpuMilli` sharing):** Calibrated against Alibaba's Fragmentation Gradient Descent (FGD) simulator (0.00 percentage-point difference on seed 42), Kuberina is tested in two regimes without reading Pod arrival order. First, in **pre-deployment node consolidation** at 60%, 70%, 80%, and 90% GPU demand (`unplaced = 0` across seeds 42 to 45), Kuberina Phase 1 places 100% of Pods with zero violations in 31.4 to 58.0 s and frees **228.5, 237.0, 270.3, and 114.5 physical GPU servers** on average compared with online FGD. Second, under **130% GPU overload** across nine independent test seeds (43 to 51, with seed 42 isolated for calibration), online FGD places **95.40% ± 0.08%** of cluster GPUs, Kuberina Phase 1 offline BFD places **97.45% ± 0.12%** in **0.61 ± 0.24 s**, and Kuberina Phase 1 + GA places **99.28% ± 0.04%** (`6,167.50 / 6,212` GPUs) in **1,775.3 ± 83.3 s** (uncontended 8 vCPU), quantifying the hardware capacity that pre-deployment batch planning recovers above online scheduling.

---

## 1. Introduction

Kubernetes is the standard control plane for distributed cloud and AI workloads, yet its default scheduler (`kube-scheduler`) is built for low-latency online admission rather than global packing quality [1]. As Pods arrive one by one, `kube-scheduler` scores feasible nodes and binds each Pod immediately without knowing future arrivals or relocating placed Pods. On heterogeneous clusters that mix multi-GPU servers, fractional GPU-sharing inference Pods, memory-heavy analytics, and I/O-bound databases, greedy online decisions leave stranded capacity across dimensions [1, 22, 35, 41]. Even state-of-the-art online GPU schedulers such as Alibaba's Fragmentation Gradient Descent (FGD) [41] leave roughly 4.6% of GPUs unallocated under overload and spread workloads across hundreds of extra servers at moderate load because an online scheduler cannot see upcoming Pods or rearrange past placements.

To recover this lost capacity where workloads are deployed in planned releases (GitOps, batch waves, or environment rollouts), placement must move from **online single-Pod reaction** to **offline full-snapshot planning**. This shift mirrors maritime logistics — specifically the **Container Stowage Planning Problem (CSPP)** on mega-vessels [1, 13, 29]. Shipping lines do not load 24,000 containers onto a vessel in random gate-arrival order; shore-based optimizers compute a verified stowage blueprint before loading begins, accounting for container sizes, reefer power plugs, hazmat separation, ballast water, and block bookings [3, 6, 12].

Kuberina brings this architecture to Kubernetes as a strictly offline command-line toolchain (ADR-0001). It never connects to `kube-apiserver`, runs no in-cluster controller loop, and never re-plans a cluster autonomously. Instead, it turns Kubernetes manifests into a reviewable, deterministic placement blueprint before `kubectl apply`.

### Contributions

This paper makes four contributions:

1. **(Architecture and Normative IR)** A decoupled offline CLI toolchain — `kuberina-forge` (Go), `kuberina-solver` (Rust), and `inspector` (Python) — linked by **Kuberina IR v1** (ADR-0002), a closed, unit-normalized schema supporting 8 resource dimensions, discrete per-device fractional GPUs (`gpuDevices`, `gpuMilli`), explicit Pod groups (`groups`), observed telemetry records (`observed`), and explicit feasibility exit codes.
2. **(Hybrid Optimization Pipeline)** An integrated solver combining Phase 0 DaemonSet ballast deduction, Phase 1 scale-invariant FFD and device-aware consolidating/overload BFD initialization, and Phase 2 Genetic Algorithm optimization with capacity-safe uniform crossover, forward-checked mutations, CPU-blocker eviction swaps, and relative convergence stopping.
3. **(Maritime Isomorphism)** A 1:1 structural mapping from maritime container stowage (ballast water, bay/slot hierarchy, hazmat segregation, block booking, and vessel trim) to Kubernetes scheduling primitives.
4. **(Synthetic and Production Trace Validation)** Independent validation on both the 8-dimensional synthetic MSC Irina cluster (620 nodes, 2,714 Pods) and Alibaba's production `cluster-trace-gpu-v2023` benchmark (1,213 GPU servers, 6,212 GPUs, ~10,800 Pods per seed), measuring both active servers freed at 60%–90% load and GPU capacity recovered at 130% overload next to calibrated FGD baselines.

---

## 2. Related Work

### 2.1. Dynamic Kubernetes Scheduling Extensions

Several systems extend Kubernetes scheduling at runtime. **Volcano** [36] and **YuniKorn** [37] add batch queues, gang scheduling, and fair-share policies for HPC and Spark/AI jobs. **Kueue** [39] enforces all-or-nothing job quota admission above `kube-scheduler`. **Descheduler** evicts Pods post-hoc when node utilization drifts, and **Trimaran** scores nodes from live load metrics.

All of these systems remain **online or reactive**: they make decisions on live queues or evict running Pods after fragmentation has already occurred. Kuberina operates upstream at pre-deployment time, computing a static placement plan that standard Kubernetes primitives (`nodeAffinity`) enforce without custom in-cluster schedulers.

### 2.2. Multi-Dimensional Bin Packing and GPU Cluster Schedulers

Server packing is an instance of the NP-hard Multi-Dimensional Bin Packing Problem (MDBP). **Google Borg** manages planetary clusters through equivalence classes and preemption, **Microsoft Tetris** aligns multi-resource vectors online, and **SAGE** [20] tunes Kubernetes deployment configurations. For GPU-sharing clusters, **Weng et al. (FGD, USENIX ATC '23)** [41] showed that fractional GPU sharing (`gpuMilli < 1000`) and multi-resource bottlenecks leave substantial unallocated GPU capacity under Best-Fit, Dot-Product, Packing, and Clustering heuristics, and introduced Fragmentation Gradient Descent to minimize online fragmentation growth per arrival.

Kuberina addresses the complementary offline question: when an operator plans a deployment snapshot in advance, how many fewer GPU servers are needed at sub-capacity load, and how much additional GPU capacity can multi-Pod combinatorial optimization unlock above the online FGD frontier?

### 2.3. Maritime Container Stowage Planning

The Container Stowage Planning Problem (CSPP) is a classic NP-hard optimization problem in operations research [2, 29]. **Pacino et al.** [13, 17] decomposed stowage into Master Bay Planning (MIP) and Slot Planning (constraint programming). **Delgado et al.** [6, 14] modeled seaworthiness and ballast tanks, and subsequent work applied genetic algorithms [11, 31, 32, 34], NSGA-III [3], and reinforcement learning [2]. Kuberina adapts CSPP's ballast deduction, bay-to-slot hierarchy, and block-booking constraints directly to Kubernetes topology and resource structures (§3.1).

### 2.4. GKE Autopilot and the Resource Canal Effect

Google Kubernetes Engine (GKE) Autopilot [23, 24] adjusts Pod vertical limits at runtime from historical telemetry and provisions new nodes elastically. Autopilot and Kuberina operate on orthogonal axes:

| Property | Google Autopilot (Temporal) | Kuberina (Spatial) |
|---|---|---|
| **Operating time** | Runtime | Pre-deployment |
| **Input** | Live consumption telemetry | Declarative `requests` (and optional offline `observed` percentiles) |
| **Cluster model** | Elastic cloud node provisioning | Fixed physical inventory (for example on-prem or reserved GPU fleets) |
| **Failure handling** | React and resize after OOM or throttling | Reject infeasible blueprints before deployment (`exit 1` or `exit 2`) |

On bounded GPU fleets where new A100, V100, or T4 nodes cannot be provisioned on demand, Kuberina's `--headroom` reserve defines fixed spatial boundaries ("canal banks") on each node while leaving burst margin (for example 20%) for runtime traffic spikes and vertical autoscalers ("water level") — a pairing we call the **Resource Canal Effect**.

---

## 3. Problem Formulation

### 3.1. Structural Isomorphism: Maritime Stowage and Kubernetes Scheduling

Mega-vessels such as the *MSC Irina* class (24,300+ TEU [7, 8, 10]) and heterogeneous Kubernetes clusters solve the same structural problem: packing multi-dimensional items into heterogeneous compartments under hard physical limits and soft operational preferences [1, 3, 6, 12, 15].

| Maritime Stowage Context | Kubernetes Scheduling Context | Kuberina Mechanism |
|:---|:---|:---|
| **Container Dimensions & Weight** | **8D Resource Requests** (CPU, RAM, GPU, storage, disk R/W, net in/out) | Multi-Dimensional Bin Packing (`ResourceVector`) |
| **Multi-Plug Reefer Slots** | **Discrete Fractional GPUs** (`gpuDevices`, `gpuMilli`) | Per-device capacity verification (`gpu_devices.rs`) |
| **Reefer / Specialized Bays** | **Hardware Labels & Taints** (`nodeSelector`, `tolerations`) | Hard CSP pre-screening (`csp.rs`) |
| **Ballast Water** | **DaemonSets** (CNI, CSI, monitoring) | Phase 0 capacity pre-deduction (`phase0.rs`) |
| **Hazmat Segregation** | **Pod Anti-Affinity** | Soft pair-collision count (`fitness.rs`) |
| **Destination Port Grouping** | **Pod Affinity** | Soft co-location rule check (`fitness.rs`) |
| **Hatch Covers / Longitudinal Bays** | **Availability Zones & Racks** (`topologySpread`) | Domain skew penalty (`fitness.rs`) |
| **Vessel Trim & Stability (GM)** | **Balanced Node Loading** | Active-node CPU utilization variance |
| **Block Booking / Slot Charter** | **Gang Scheduling** (`groups`: `min_members`, `colocate`) | Coupled CSP forward checking & Gang Repair |
| **Storm Sea-Margin** | **Runtime Burst Headroom** (`--headroom`) | Dual reserved vs. hardware capacity model |
| **BAPLIE Stowage File** | **IR v1 Blueprint YAML** (`kuberina_solution.yaml`) | Verified output linked by `kuberina-forge out` |

### 3.2. Formal Model

#### Sets and Parameters

| Symbol | Definition |
|---|---|
| $\mathcal{N} = \{n_1, \ldots, n_m\}$ | Cluster nodes |
| $\mathcal{P} = \{p_1, \ldots, p_k\}$ | Unrolled Pods to place (after replica expansion, excluding DaemonSets) |
| $\mathcal{R}$ | Eight resource dimensions: $\{\text{cpu}, \text{ram}, \text{gpu}, \text{storage}, \text{disk\_read}, \text{disk\_write}, \text{net\_in}, \text{net\_out}\}$ |
| $\mathcal{G} = \{G_1, \ldots, G_q\}$ | Explicit or inline Pod groups (gangs), each with `min_members` and `colocate` |
| $\mathcal{D} = \{d_1, \ldots, d_h\}$ | DaemonSets subtracted in Phase 0 |
| $\text{req}_i^r$ | Declared request of Pod $p_i$ on dimension $r \in \mathcal{R}$ |
| $C_j^r$ | Net allocatable capacity of node $n_j$ on dimension $r$ after Phase 0 DaemonSet deduction (unconstrained dimensions default to $+\infty$) |
| $D_j \in \mathbb{N}$ | Optional discrete GPU device count (`gpuDevices`) on node $n_j$, each device holding $1{,}000$ milli-GPU |
| $(g_i, \mu_i)$ | Device count $g_i = \text{req}_i^{\text{gpu}}$ and per-device share $\mu_i \in (0, 1000]$ (`gpuMilli`) of Pod $p_i$ |

Kuberina packs against Kubernetes `requests` rather than `limits`. Packing against `requests` matches the admission arithmetic of `kube-scheduler`, so every feasible blueprint is accepted by the cluster. Because burstable Pods can consume above their requests up to their limits at runtime, operators use `--headroom` to hold back burst margin on every node.

#### Phase 0: DaemonSet Pre-deduction

For each node $n_j$ and constrained dimension $r \in \mathcal{R}$:

$$C_j^r = C_{j,\text{raw}}^r - \sum_{d \in \mathcal{D}} \mathbb{1}[\text{eligible}(d, n_j)] \cdot \text{res}_d^r$$

DaemonSet GPU requests reduce $C_j^{\text{gpu}}$ without consuming discrete `gpuDevices` slots (IR v1 §2). When `--headroom h` is given ($h \in [0, 100)$), the optimizer plans against reserved capacities $\tilde{C}_j^r = (1 - h/100) C_j^r$, while final hardware feasibility and utilization reporting are evaluated against real net capacities $C_j^r$.

#### Decision Variables and Admission Modes

Each chromosome is a Pod-level vector $\mathbf{s} = [s_1, \ldots, s_k]$ where $s_i \in \{0, \ldots, m-1\}$ names the assigned node, or $s_i = \text{UNPLACED}$ when admission control is enabled:

- **Default deployment mode (no `--admission`):** Every Pod must be placed ($s_i \neq \text{UNPLACED}$ for all $i$). `kuberina-forge out` accepts only blueprints in this mode with `feasible: true`.
- **Benchmark admission modes (`--admission free` or `--admission in-order`):** Used when workload demand exceeds 100% of cluster capacity. `free` selects any feasible subset of Pods without reading arrival order; `in-order` enforces the online rule that no unplaced Pod could fit in place of a later-arriving placed Pod.

#### Hard Constraints

1. **8D Vector Capacity:** For every node $n_j$ and dimension $r \in \mathcal{R}$, $\sum_{i: s_i = j} \text{req}_i^r \le C_j^r$.
2. **Per-Device Fractional GPU Packing (`gpuDevices`):** On any node $n_j$ declaring $D_j$ devices, there must exist a mapping of each placed GPU Pod's $g_i$ requested devices to distinct physical devices on $n_j$ such that the sum of $\mu_i$ on each device does not exceed $1{,}000$ milli-GPU. For example, a node with $D_j = 8$ devices each 60% used ($3.2$ GPUs free in aggregate) cannot host a Pod requesting $\mu_i = 500$ milli-GPU.
3. **NodeSelector and Taints:** $s_i = j \implies \text{Selector}(p_i) \subseteq \text{Labels}(n_j) \land \text{Taints}(n_j) \subseteq \text{Tolerations}(p_i)$.
4. **Gang Admission and Co-location:** Each group $G \in \mathcal{G}$ must place at least `min_members` Pods (or zero), and when `colocate = true`, all placed members must share one node.

#### Objective Function

To allow evolutionary navigation away from infeasible states without creating flat $+\infty$ plateaus, the solver minimizes a scalarized objective (`solver/src/fitness.rs`):

$$\min F(\mathbf{s}) = \Phi_{\text{hard}}(\mathbf{s}) + w_{\text{node}} f_{\text{nodes}}(\mathbf{s}) + w_{\text{frag}} f_{\text{frag}}(\mathbf{s}) + w_{\text{aff}} f_{\text{aff}}(\mathbf{s}) + w_{\text{var}} f_{\text{var}}(\mathbf{s}) + w_{\text{spread}} f_{\text{spread}}(\mathbf{s}) + f_{\text{unplaced}}(\mathbf{s})$$

with default weights $w_{\text{node}} = 10$, $w_{\text{frag}} = 1$, $w_{\text{aff}} = 5$, $w_{\text{var}} = 2$, and $w_{\text{spread}} = 3$:

- **$f_{\text{nodes}}$:** Count of active nodes ($y_j = 1$).
- **$f_{\text{frag}}$:** Sum of unused constrained capacity on active nodes across $\mathcal{R}$, **plus stranded GPU capacity** (`gpu_stranding.rs`) on partially used discrete GPU devices ($0 < \text{free}_{\text{dev}} < 1{,}000$ milli-GPU), which penalizes splitting fractional GPU Pods across separate cards.
- **$f_{\text{aff}}$:** Unmet declaration-level or Pod-level `affinity` entries (none of the named targets shares the node) plus distinct co-located `antiAffinity` Pod pairs, following Kubernetes node-domain semantics (`ir-v1.md` §3.1.1).
- **$f_{\text{var}}$:** Sample variance of CPU utilization across active nodes.
- **$f_{\text{spread}}$:** Sum of $\max(0, \text{skew} - \text{maxSkew})$ across `zone` and `rack` domains.
- **$f_{\text{unplaced}}$ (`unplaced_term.rs`):** Zero without `--admission`. Under admission, each declined Pod pays $W_{\text{pod}} + W_{\text{gpu}} \cdot \text{req}_i^{\text{gpu}}$, where $W_{\text{pod}} = 2(w_{\text{node}} + w_{\text{frag}} C_{\max})$ ensures placing any Pod beats emptying any node, and whenever any Pod requests GPU ($\text{req}_i^{\text{gpu}} > 0$), $W_{\text{gpu}} = 32{,}000 \cdot W_{\text{pod}}$ so that even $0.001$ GPU ($1$ milli-GPU) strictly dominates zero-GPU Pod count.
- **$\Phi_{\text{hard}}$:** Continuous penalty (`1,000,000` base plus scaled overflow/selector/gang penalties, plus the full-workload unplaced charge under admission so a capacity breach never trades off against placed GPUs). Regardless of $F(\mathbf{s})$, final CLI classification (`Verdict`) rejects any plan with non-zero hard violations (`exit 1` hardware breach, `exit 2` headroom reserve breach, `exit 0` feasible).

---

## 4. Architecture and Optimization Pipeline

### 4.1. Three-Component Toolchain and Kuberina IR v1

Kuberina is split into three language-specialized components connected by Kuberina IR v1 (`docs/references/ir-v1.md`):

1. **`kuberina-forge` (Go):** The only component that parses Kubernetes API objects. `kuberina-forge in` reads raw manifests from files, directories, or `stdin` (`helm template ./chart | kuberina-forge in -`), sums container and init-container requests as `kubelet` does, converts Kubernetes quantities (`2Ti`, `16000m`), resolves `matchLabels` selectors to `namespace/name` targets, and emits `Infrastructure` and `Workloads` IR v1 documents. After solving, `kuberina-forge out` verifies blueprint metadata and injects a required `nodeAffinity` rule into the original YAML trees while preserving images, probes, environment variables, and comments intact.
2. **`kuberina-solver` (Rust):** Reads closed IR v1 YAML (`#[serde(deny_unknown_fields)]`, rejecting unknown or legacy flat keys at parse time), runs Phase 0–2 optimization, classifies the solution against real and reserved capacities, and writes a `Blueprint` document.
3. **`inspector` (Python):** An independent validator and HTML heatmap generator that re-reads `Infrastructure`, `Workloads`, and `Blueprint` from scratch without sharing solver code, verifying all 8 resource dimensions, exact backtracking per-device GPU feasibility, selectors, affinity counts, and admission rules.

### 4.2. Phase 1: Scale-Invariant FFD and Device-Aware BFD

On general multi-dimensional clusters without discrete `gpuDevices` (such as MSC Irina), `phase1_ffd.rs` computes a scale-invariant synthetic volume for each Pod:

$$V_i = \sum_{r \in \mathcal{R},\, \max_j C_j^r < \infty} w_r \cdot \frac{\text{req}_i^r}{\max_j C_j^r}$$

Normalizing each dimension by the largest node capacity $\max_j C_j^r$ prevents native unit magnitudes (MB/s vs. cores vs. GiB) from distorting Pod ordering. Pods are sorted in descending order of $V_i$ (gangs first, checked by CSP forward checking `can_place_gang`) and placed by First-Fit Decreasing.

On heterogeneous GPU clusters declaring `gpuDevices` (`device_bfd.rs`), CPU-only Pods can otherwise land on GPU nodes first and exhaust host CPU while leaving GPUs idle, and heterogeneous node ratios (for example 8-GPU nodes with 12 CPU/GPU alongside 2-GPU nodes with 32–52 CPU/GPU) require best-fit matching rather than first-fit:

- **Consolidating Device BFD (default mode, `unplaced = 0`):** Nodes are ordered by descending `(gpu, cpu, ram)` capacity, and Pods are ordered with multi-GPU Pods (`devices > 1`) first and then by descending multi-resource scarcity $\text{share}(\text{cpu}) + \text{share}(\text{ram}) + 2\,\text{share}(\text{gpu})$. The solver binary-searches the smallest prefix $K \in [1, m]$ of nodes that packs 100% of Pods feasibly, scoring candidate nodes within the prefix by normalized dot-product alignment (plus an active-node bonus of $0.05$) minus half the added device stranding.
- **Overload Device BFD (`--admission free`, without reading `arrival`):** GPU Pods are sorted ahead of CPU-only Pods and placed onto the feasible node and device leaving the tightest post-placement `(device residual milli-GPU, node residual CPU)`. This packs low-CPU whole-GPU Pods onto 8-GPU servers while preserving high-CPU-per-GPU 2-GPU servers for shared fractional-GPU Pods in under one second.

### 4.3. Phase 2: Capacity-Safe Genetic Algorithm

Starting from the Phase 1 seed (with `population_size = 1024`, `tournament_size = 5`, `max_generations = 1000` for workloads $> 500$ Pods), Phase 2 evolves the population in parallel across CPU threads using deterministic per-individual RNG streams seeded from `StdRng::seed_from_u64(42)`:

1. **Capacity-Safe Uniform Crossover (`ga_crossover.rs`):** On nearly full clusters, blind uniform crossover breaches node capacity in roughly half of offspring (`2026-11-08-ga-moves-within-capacity.md`). `crossover_within_capacity` inherits gene $i$ from parent A or B at 50% probability when that node fits on all 8 dimensions and discrete GPU devices, tries the alternate parent next, falls back to any eligible fitting node, or leaves the Pod `UNPLACED` under free admission — guaranteeing zero capacity breaches in crossover offspring. When gangs are present, `gang_repair` restores fractured gangs to a feasible parent state.
2. **Forward-Checked Mutations and CPU-Blocker Eviction (`ga_mutation.rs`, `admission_swap.rs`):** Mutation is parameterized by expected relocations per child ($\mu = 4.0$, giving per-gene rate $p_m = \min(1, \mu / k)$) so mutation locality stays invariant to cluster size $k$. Every `place`, `move`, and `swap` candidate is filtered through `Packing` capacity and selector checks. Under `--admission free`, 20% of selected placed genes are unplaced (`UNPLACE_SHARE = 0.2`), and 20% of child mutations end with a **trade operator** (`TRADE_SHARE = 0.2`, `trade_random_gpu_pod`): it evicts one placed Pod — including **zero-GPU CPU-only Pods** that exhaust host CPU alongside idle GPUs — and refills that node greedily with unplaced Pods ordered by largest GPU and lowest CPU first.
3. **Relative Early Stopping (`phase2_ga.rs`):** To prevent floating-point drift of $10^{-9}$ from running out the generation budget on converged instances, the stale counter resets only when cumulative improvement exceeds `min_relative_improvement = 10^{-4}` (0.01% of current best fitness) within `early_stop_generations = 200`.

---

## 5. Security and Pre-deployment Auditability

Dynamic runtime scheduling delegates placement safety — such as keeping PII-processing workloads off nodes hosting public-facing services — entirely to live admission webhooks [26, 35, 40]. By resolving topology offline into a static IR v1 `Blueprint` before deployment, Kuberina turns placement into a version-controlled CI/CD artifact [20]. Security and platform teams can run `inspector/inspector.py`, policy checks, and diff reviews on the exact Pod-to-node mapping in pull requests; if `kuberina-solver` exits `1` or `2`, or if policy checks fail, the pipeline stops before any manifest reaches `kube-apiserver`.

---

## 6. Evaluation I: Synthetic 8-Dimensional Benchmark (MSC Irina)

### 6.1. Instance and Constraints

Our first evaluation tests 8-dimensional vector packing, DaemonSet deduction, `--headroom` reserves, and soft affinity rules on the deterministic MSC Irina benchmark (`bench/gen_irina_testdata.py`, `SEED = 42`), committed in IR v1 form at `096177e` (`docs/references/sessions/2026-11-01-irina-with-affinity.md`):

| Parameter | Value |
|---|---|
| **Nodes** | 620 total: 400 standard (64 CPU, 256 GiB), 120 memory-optimized (32 CPU, 512 GiB), 100 GPU (48 CPU, 192 GiB, 8 GPU) |
| **DaemonSets (Phase 0)** | 4 per node (2.25 CPU, 2.75 GiB RAM, 8.5 GiB storage, 21/28 MB/s disk R/W, 70/105 MB/s net in/out) |
| **Workloads** | 2,714 Pods across 49 services; 0 Pod groups (`|G| = 0`) |
| **Soft affinity rules** | 14 self-anti-affinity spread services (35,232 Pod pairs), 5 cross-tier anti-affinity rules (11,440 pairs), 10 affinity chain links (674 entries) |

Post-DaemonSet cluster fill across the eight dimensions is led by **`disk_write` at 56.8%** (194,790 / 342,640 MB/s), followed by `net_out` (34.8%), `net_in` (32.1%), `disk_read` (31.0%), `cpu` (21.9%), `gpu` (19.0%), `storage` (16.0%), and `ram` (15.4%). Because `disk_write` binds long before CPU, active-node consolidation on this instance is governed by disk write throughput rather than CPU utilization.

### 6.2. Results: Full Packing and 20% Headroom

Table 1 reports the two complete verified configurations at commit `096177e` (`docs/references/sessions/2026-11-01-irina-with-affinity.md`), together with the full-packing run after capacity-safe GA mutations at `7da3068` (`docs/references/sessions/2026-11-08-ga-moves-within-capacity.md`), all on an 8-vCPU Linux x86_64 workstation (13 GiB RAM):

| Metric | Full Packing (`096177e`) | Full Packing, Capacity-Safe GA (`7da3068`) | 20% Headroom (`096177e`) | Selector-Aware Random (10,000 trials) |
|---|---|---|---|---|
| **Pods placed** | 2,714 / 2,714 (100%) | 2,714 / 2,714 (100%) | 2,714 / 2,714 (100%) | 2,714 / 2,714 |
| **Hard violations (8 dims + selector)** | **0** | **0** | **0** | 378 best (439.6 ± 16.0 mean) |
| **Active nodes** | 540 / 620 (80 freed, 12.9%) | **527 / 620** (93 freed, 15.0%) | 615 / 620 (5 freed, 0.8%) | — |
| **Matched LP lower bound** | 353 (real `disk_write`) | 353 (real `disk_write`) | 441 (reserved `disk_write`) | — |
| **Approximation ratio ($\alpha$)** | **1.5297** | **1.4929** | **1.3946** | — |
| **FFD seed fitness** | 1,587,653.13 | 1,587,653.13 | 2,311,466.13 | — |
| **Final fitness** | 1,587,391.13 | 1,518,026.65 | 2,310,768.11 | — |
| **Soft affinity violations (seed → final)** | 1,017 → **964** | 1,017 → **566** | 1,099 → **960** | — |
| **Topology spread penalty** | 17.00 | 17.00 | 22.00 | — |
| **Generations run** | 330 / 1,000 (early stop) | 1,000 / 1,000 | 429 / 1,000 (early stop) | — |
| **Wall-clock time** | 864.67 s | 2,726.98 s | 1,097.14 s | — |

### 6.3. Analysis of MSC Irina Findings

- **Feasibility, LP bounds, and Monte Carlo significance:** `inspector.py` and `bench/mathematical_proof.py` confirm zero capacity overflow across all eight real post-DaemonSet dimensions and zero selector violations ($p < 10^{-4}$ against 10,000 random and selector-aware random trials, whose best trial suffered 378 violations). Under `--headroom 20`, reserving 20% of every node for the Resource Canal raises active nodes from 540 to 615 while keeping max node CPU below 80%.
- **Impact of capacity-safe GA moves:** At `096177e`, blind GA moves frequently overflowed nodes and were discarded by selection, so the GA stopped early at generation 330 on 540 nodes with 964 soft affinity violations. Restricting `move` and `swap` to capacity-feasible targets (`7da3068`) kept every offspring valid, allowing the GA to evacuate **13 additional nodes** (540 → 527) and eliminate **398 more affinity violations** (964 → 566) across 1,000 generations.
- **Honest limits on soft affinity weight and string lookup cost:** Even at 566 violations, soft affinity rules are not reduced to zero because default weights value one affinity violation at $w_{\text{aff}} = 5$ (`0.30%` of total fitness at `096177e`) against $w_{\text{frag}} = 1$ summed across large MB/s throughput numbers (`99.35%` of total fitness). In addition, string-based target resolution in `compute_affinity_violations` accounts for 8.96 ms of the 12.31 ms per fitness evaluation on MSC Irina (`2026-11-01-irina-with-affinity.md`), an engineering bottleneck tracked for index pre-resolution.

---

## 7. Evaluation II: Production GPU Trace (Alibaba `cluster-trace-gpu-v2023`)

Synthetic benchmarks cannot prove external validity on real hardware ratios and workload distributions. We therefore evaluate Kuberina on Alibaba's production GPU cluster trace (`alibaba/clusterdata`, `cluster-trace-gpu-v2023`, commit `3858992c`) against the published scheduling policies of **Weng et al. (USENIX ATC '23)** [41].

### 7.1. Cluster Profile, Referee Calibration, and Experimental Design

Following the upstream benchmark setup (`hkust-adsl/kubernetes-scheduler-simulator`, commit `8f3d6417`), the cluster consists of **1,213 GPU servers holding 6,212 physical GPUs** (`openb_node_list_gpu_node.csv`, excluding 310 CPU-only nodes): 617 8-GPU nodes (~12 CPU cores per GPU), 54 4-GPU nodes, 518 2-GPU nodes (32–52 CPU cores per GPU), and 24 1-GPU nodes. The default trace (`openb_pod_list_default.csv`, 8,152 base Pods) includes 1,088 CPU-only Pods and 7,064 GPU Pods, of which **3,078 (43.6%) request fractional shared GPUs** (`gpu_milli < 1000`, down to 50 milli-GPU) and 75 request multiple GPUs (`num_gpu > 1`), with no Pod departures. For each random seed (`42` through `51`), the upstream `tune = 1.3` sampler scales arrivals up to **130% of cluster GPU capacity** (~8,075 GPUs across 10,766 to 10,866 Pods).

**Referee calibration (`2026-10-31-fgd-simulator-calibration.md`):** Running the upstream Go simulator on our 8-vCPU host with seed 42 reproduced **95.29%** GPU allocation for `06-FGD` and **93.13%** for `05-BestFit` at 130% arrived demand — a **0.00 percentage-point difference** from the published `analysis_allo_discrete.csv` (~2,164 s wall clock and 2.8 GB RAM per simulator cell). A standalone Go tool (`forge/cmd/alibaba-tune-sequence`) reproduces the simulator's exact PRNG arrival sequences across all 43,335 logged Pods of seeds 42 to 45 Pod-for-Pod in 0.05 s per seed.

**Two complementary experiments (`00_plan.md`, decision 20):** Because Kuberina is an offline snapshot planner and FGD is an online Pod-by-Pod scheduler, a single overload number can be misread. We evaluate both operating regimes without giving Kuberina access to the `arrival` field:

1. **Experiment 1 — Pre-deployment Node Consolidation (60%, 70%, 80%, and 90% GPU demand):** Both Kuberina and the online baselines receive the exact same feasible Pod set (`unplaced = 0`, 100% of Pods placed, compatible with `kuberina-forge out`, `arrival` omitted from the YAML). We compare active GPU servers used and partial-device stranded GPUs across seeds 42 to 45 against the simulator's logged placements for `06-FGD`, `05-BestFit`, and `01-Random`.
2. **Experiment 2 — 130% Overload Capacity Evaluation:** Seed **42 is isolated as the calibration seed** (inspected during solver development), and **seeds 43 to 51 (`n = 9`) form the held-out test set**. We report three columns side by side: (1) Published FGD online, (2) Kuberina Phase 1 offline BFD (`--admission free --no-ga`), and (3) Kuberina Phase 1 + Phase 2 GA (`--admission free`).

### 7.2. Experiment 1: Pre-deployment Node Consolidation (60% to 90% GPU Demand)

Table 2 reports mean results across seeds 42 to 45 (`n = 4` for FGD, Best-Fit, and Kuberina; `n = 3`, seeds 42 to 44, for Random) at commit `f4a8a88` (`docs/references/sessions/2026-11-29-alibaba-node-consolidation.md`):

| Arrived GPU Load | Metric | FGD (Online) | Best-Fit (Online) | Random (Online, `n = 3`) | Kuberina Phase 1 (Offline) | Kuberina vs. FGD |
|---|---|---|---|---|---|---|
| **60%** (~4,964 Pods) | Pods rejected | 0 | 0 | 3.00 | **0** | 0 (`100%` placed) |
| **60%** | Active GPU servers | 776.50 ± 6.76 | 943.00 ± 1.41 | 1,209.00 ± 2.00 | **548.00 ± 2.16** | **−228.50 servers (−29.4%)** |
| **60%** | Stranded GPU | 174.82 | 225.07 | 459.34 | 181.32 | +6.50 GPUs |
| **70%** (~5,811 Pods) | Pods rejected | 0 | 0 | 7.33 | **0** | 0 (`100%` placed) |
| **70%** | Active GPU servers | 902.75 ± 8.69 | 1,025.75 ± 1.26 | 1,212.00 ± 0.00 | **665.75 ± 5.12** | **−237.00 servers (−26.3%)** |
| **70%** | Stranded GPU | 201.12 | 259.37 | 491.62 | 278.37 | +77.25 GPUs |
| **80%** (~6,635 Pods) | Pods rejected | 0 | 0 | 13.67 | **0** | 0 (`100%` placed) |
| **80%** | Active GPU servers | 1,028.50 ± 2.52 | 1,108.00 ± 0.82 | 1,213.00 ± 0.00 | **758.25 ± 3.86** | **−270.25 servers (−26.3%)** |
| **80%** | Stranded GPU | 230.06 | 296.06 | 509.74 | 283.06 | +53.00 GPUs |
| **90%** (~7,486 Pods) | Pods rejected | 0 | 0 | 190.00 | **0** | 0 (`100%` placed) |
| **90%** | Active GPU servers | 1,155.75 ± 4.03 | 1,190.25 ± 0.50 | 1,213.00 ± 0.00 | **1,041.25 ± 0.96** | **−114.50 servers (−9.9%)** |
| **90%** | Stranded GPU | 259.30 | 330.05 | 498.15 | **233.30** | **−26.00 GPUs** |

**Findings and trade-offs:** Across all 16 snapshots, Kuberina placed 100% of Pods with zero inspector violations in **31.42 s (60%), 46.91 s (70%), 50.84 s (80%), and 58.02 s (90%)**. By binary-searching the smallest feasible prefix of high-capacity nodes (`consolidating_device_seed`), Kuberina keeps **665.0, 547.3, 454.8, and 171.8 physical GPU servers completely idle** at 60%–90% load — freeing **114.5 to 270.3 more servers than online FGD** for power-down or separate clusters. At 60%–80% load, packing into 26%–29% fewer active servers leaves 6.50 to 77.25 more partial-device stranded GPUs inside the active servers than FGD (trading intra-node slack for whole-server evacuation); at 90% load, Kuberina uses both **114.5 fewer servers** and leaves **26.00 fewer stranded GPUs** than FGD (`233.30` vs. `259.30`).

### 7.3. Experiment 2: 130% Overload Capacity Evaluation (Seeds 43 to 51)

Table 3 presents the held-out overload evaluation at 130% GPU demand (`docs/references/sessions/2026-12-01-alibaba-overload-ceiling.md`), with calibration seed 42 isolated at the top and summary statistics computed strictly over independent test seeds 43 to 51 (`n = 9`):

| Seed | Split | Pods Offered | Published FGD Online | Kuberina Phase 1 BFD (Offline, `--no-ga`) | Kuberina Phase 1 + GA (Offline, 1,000 gens) | Phase 1 Wall | Phase 1 + GA Wall | Inspector Violations |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `42` | Calibration | 10,866 | 95.29% | 97.30% (6,044.07 GPUs) | 99.24% (6,164.57 GPUs) | 0.57 s | 1,759.40 s | 0 |
| `43` | Test | 10,793 | 95.32% | 97.46% (6,054.08 GPUs) | 99.31% (6,168.90 GPUs) | 0.52 s | 1,641.31 s | 0 |
| `44` | Test | 10,863 | 95.44% | 97.25% (6,041.07 GPUs) | 99.21% (6,162.90 GPUs) | 0.46 s | 1,752.14 s | 0 |
| `45` | Test | 10,813 | 95.48% | 97.50% (6,056.40 GPUs) | 99.30% (6,168.75 GPUs) | 0.50 s | 1,792.74 s | 0 |
| `46` | Test | 10,814 | 95.49% | 97.47% (6,054.62 GPUs) | 99.30% (6,168.49 GPUs) | 0.53 s | 1,733.94 s | 0 |
| `47` | Test | 10,831 | 95.27% | 97.26% (6,041.79 GPUs) | 99.21% (6,162.87 GPUs) | 0.48 s | 1,748.80 s | 0 |
| `48` | Test | 10,805 | 95.37% | 97.41% (6,051.04 GPUs) | 99.31% (6,169.03 GPUs) | 0.46 s | 1,754.79 s | 0 |
| `49` | Test | 10,835 | 95.47% | 97.53% (6,058.56 GPUs) | 99.28% (6,167.10 GPUs) | 0.46 s | 1,860.43 s | 0 |
| `50` | Test | 10,766 | 95.35% | 97.63% (6,064.79 GPUs) | 99.31% (6,169.42 GPUs) | 1.03 s | 3,726.38 s* | 0 |
| `51` | Test | 10,859 | 95.43% | 97.51% (6,057.14 GPUs) | 99.32% (6,170.02 GPUs) | 1.03 s | 1,918.25 s | 0 |
| **Mean ± SD (`43`–`51`)** | **Test (`n = 9`)** | **10,820** | **95.40% ± 0.08%** | **97.45% ± 0.12%** (`6,053.28` GPUs) | **99.28% ± 0.04%** (`6,167.50` GPUs) | **0.61 ± 0.24 s** | **1,992.1 ± 655.1 s** (`1,775.3 ± 83.3 s` uncontended*) | **0 / 20** |

*\*During seed 50, a second solver worker overlapped on the same 8 vCPU (`3,726.38 s`); across the 8 uncontended test seeds, Phase 1 + GA took `1,775.30 ± 83.25 s` (~29.6 minutes), and an uncontended run of seed 50 produced the identical `6,169.42` GPUs.*

**Analysis — quantifying the value of pre-deployment foresight:**

1. **Zero calibration leakage and strict `arrival` independence:** Held-out test seeds 43 to 51 (`97.45%` Phase 1, `99.28%` Phase 1 + GA) exceed calibration seed 42 (`97.30%`, `99.24%`). Stripping `arrival` from every declaration in `seed42/workloads.yaml` produces a byte-for-byte identical 463,362-byte blueprint.
2. **Contribution of both algorithmic phases:** Seeing the full workload snapshot allows Phase 1 device-aware BFD to match low-CPU whole-GPU Pods onto 8-GPU servers and fractional-GPU Pods onto CPU-rich 2-GPU servers before placing CPU-only Pods, recovering **+2.05 percentage points (+126.9 physical GPUs)** over online FGD in **0.61 s**. Phase 2 GA then recovers an additional **+1.84 percentage points (+114.2 physical GPUs)** through capacity-safe trades, zero-GPU CPU-blocker eviction, and `gpuMilli` pairing — filling **6,167.50 of 6,212 GPUs (99.28%)** and leaving only **44.50 GPUs unused** across all 1,213 servers.
3. **Fair scope boundary (offline vs. online):** This +3.88 percentage-point gain (+241.1 GPUs) is the return on batching workloads into a pre-deployment snapshot rather than admitting Pods one at a time. When forced to admit a strict arrival-order prefix without skipping hard Pods (`2026-11-28-e1-cross-check-ga.md`, ADR-0003), FGD reached arrival index 7,885 before its first rejection on seed 42 against 7,775 for Kuberina's in-order walk and 7,537–7,666 for arrival-prefix GA, and Phase 2 GA requires ~29.6 minutes per 10,800-Pod overload solve. Kuberina is therefore a pre-deployment capacity planner, not a millisecond online scheduler.

---

## 8. Discussion and Threats to Validity

### 8.1. Requests vs. Runtime Consumption

Packing against `requests` guarantees compatibility with `kube-scheduler` admission, so Kuberina's "zero hard violations" proof covers reserved capacity rather than transient runtime spikes from burstable Pods. Operators mitigate burst overcommit with `--headroom` (§6.2). While IR v1 already parses an optional `observed` usage block (`p50`, `p95`, `p99`, `peak` vectors and `exceeded_request_fraction`, `ir-v1.md` §3.3), packing directly against observed percentiles changes the admission guarantee and awaits production telemetry studies.

### 8.2. Remaining Engineering and Benchmark Limits

In accordance with our proof-of-work policy, we state the current limits of the codebase directly:

1. **Zero Pod groups in benchmark datasets (`|G| = 0`):** IR v1 supports explicit `groups` with `min_members`, `colocate`, and `nodeSelector`, and unit tests verify CSP forward checking and gang repair. However, neither `gen_irina_testdata.py` nor Alibaba's `openb_pod_list_default` contains multi-Pod gangs, so gang scheduling has not yet been stress-tested at thousand-Pod cluster scale.
2. **Topology spread domain keys:** `compute_topology_spread_penalty` currently evaluates `zone` and `rack` keys and assigns zero penalty to unmapped keys such as `topology.kubernetes.io/zone` emitted by `kuberina-forge in`.
3. **String-hashed affinity lookup cost:** On workloads with dense affinity graphs (MSC Irina), rebuilding string identity maps costs 8.96 ms per fitness call; pre-resolving targets to integer Pod indices at load time will cut multi-hundred-generation GA runtimes substantially.

---

## 9. Conclusion and Future Work

We presented Kuberina, an offline pre-deployment planning toolchain for heterogeneous Kubernetes clusters grounded in a structural isomorphism with maritime container stowage planning. Through Kuberina IR v1, `kuberina-forge`, `kuberina-solver`, and the independent `inspector` validator, Kuberina separates global combinatorial optimization from the live Kubernetes control plane.

Across both synthetic 8-dimensional workloads (MSC Irina: 620 nodes, 2,714 Pods) and Alibaba's production GPU trace (1,213 GPU servers, 6,212 GPUs), every blueprint emitted by Kuberina satisfies 100% of hard capacity, per-device fractional GPU, and selector constraints under independent verification. On the Alibaba trace, pre-deployment snapshot planning frees **114.5 to 270.3 active GPU servers** at 60%–90% load (`unplaced = 0`) and raises 130%-overload GPU allocation from **95.40% ± 0.08%** (online FGD) to **97.45% ± 0.12%** in **0.61 s** (Phase 1 BFD) and **99.28% ± 0.04%** in **29.6 minutes** (Phase 1 + GA) across nine held-out test seeds — turning placement from an opaque runtime heuristic into an auditable pre-deployment engineering artifact.

**Future work** focuses on (1) integer-indexed affinity and standard Kubernetes topology-key evaluation, (2) cluster-scale gang benchmarks (`64–256` GPU distributed training jobs), (3) incremental delta re-planning for partial deployment updates, and (4) evaluating observed-usage (`p95`/`p99`) Resource Canal sizing on production telemetry.

---

## 10. Author Contributions

Using the CRediT (Contributor Roles Taxonomy) framework:

* **Conceptualization:** Dinh Tan Dung formulated the research direction and defined the structural isomorphism between maritime container stowage (CSPP) and Kubernetes Pod scheduling, including the Resource Canal model.
* **Methodology & Data Curation:** Dinh Tan Dung designed the maritime-to-Kubernetes constraint taxonomy, the IR v1 architecture (ADR-0001, ADR-0002), the MSC Irina benchmark parameters, and the two-experiment Alibaba trace validation protocol (ADR-0003, `00_plan.md` decision 20).
* **Writing – Original Draft:** Dinh Tan Dung authored the foundational manuscript and architectural design notes.
* **Formal Analysis, Software, & Validation:** AI research assistants (Anthropic Claude and Google Gemini) implemented `kuberina-forge` (Go), `kuberina-solver` (Rust), `inspector` (Python), and `bench/` verification and trace-evaluation harnesses, executed the benchmarks, and updated the manuscript against repository session records under the author's direction and audit.

## 11. Data Availability

All source code (`forge/`, `solver/`, `inspector/`, `bench/`, `research/`), IR v1 specifications (`docs/references/ir-v1.md`), synthetic datasets (`solver/testdata/irina_*.yaml`), raw benchmark outputs (`docs/plans/benchmarks/`), and provenance session records (`docs/references/sessions/`) are available under the **GNU Affero General Public License v3.0 (AGPLv3)** at [https://github.com/AlexanderSlokov/kuberina](https://github.com/AlexanderSlokov/kuberina):

- **MSC Irina runs (§6):** Commits `096177e` and `7da3068`, recorded in `docs/references/sessions/2026-11-01-irina-with-affinity.md` and `docs/references/sessions/2026-11-08-ga-moves-within-capacity.md`.
- **Alibaba FGD calibration (§7.1):** Commit `c15a04c`, recorded in `docs/references/sessions/2026-10-31-fgd-simulator-calibration.md` (`alibaba/clusterdata` at `3858992c`, `hkust-adsl/kubernetes-scheduler-simulator` at `8f3d6417`).
- **Alibaba Experiment 1 consolidation (§7.2):** Commit `f4a8a88` (`solver/src` at `006b1ab`), recorded in `docs/references/sessions/2026-11-29-alibaba-node-consolidation.md`.
- **Alibaba Experiment 2 overload evaluation (§7.3):** Commits `6775cc4`, `480d16b`, and `cdf532e` (`solver/src` at `006b1ab`), recorded in `docs/references/sessions/2026-12-01-alibaba-overload-ceiling.md`.

## Acknowledgments

The author acknowledges Anthropic's Claude and Google's Gemini models as collaborative engineering and research assistants for Rust and Go implementation, mathematical verification, experimental auditing, and Simplified Technical English editing.

---

## References

[1] Kuberina project documentation, architecture decision records (`ADR-0001`–`ADR-0003`), and design notes (`docs/`).

[2] A. Tanaka et al., "A Benchmark Study of Deep Reinforcement Learning Algorithms for the Container Stowage Planning Problem," arXiv:2510.02589, 2025.

[3] Z. Wang et al., "Many-Objective Container Stowage Optimization Based on Improved NSGA-III," *Journal of Marine Science and Engineering*, vol. 10, no. 4, p. 517, 2022.

[4] "Integrating container stowage plan and yard operations," loadmaster.ai. [Online]. Available: https://loadmaster.ai/integrating-stowage-and-yard-planning-in-port-operations/

[5] P. Kaminsky, "A Multi-stage Decomposition Heuristic for the Container Stowage Problem," University of California, Berkeley, 2008.

[6] A. Delgado et al., "An accurate model for seaworthy container vessel stowage planning with ballast tanks," DTU Orbit, 2012.

[7] "How Many Containers Fit on a Cargo Ship? (2026 Guide)," Ship4wd. [Online]. Available: https://ship4wd.com/logistics-shipping/how-many-containers-fit-on-a-cargo-ship

[8] "What is the largest container ship in the world?" Shipping Containers. [Online]. Available: https://shipping-containers.com.au/what-is-the-largest-container-ship-in-the-world/

[9] "The Growing Role of Mega-Ships in International Shipping," IoSCM. [Online]. Available: https://www.ioscm.com/blog/the-growing-role-of-mega-ships-in-international-shipping/

[10] "What Is A TEU? Calculating Cargo Ship Capacity (With Examples)," CHS Container Group. [Online]. Available: https://chs-containergroup.com/us/what-is-a-teu-shipping/

[11] L. Weiss-Cohen and L. Coelho, "Container Vessel Stowage Planning System Using Genetic Algorithm," Semantic Scholar, 2008.

[12] "An AIMMS-based decision-making model for optimizing the intelligent stowage of export containers in a single bay," *Discrete and Continuous Dynamical Systems - S*, 2019.

[13] D. Pacino, "Fast Generation of Container Vessel Stowage Plans," Ph.D. thesis, IT University of Copenhagen, 2012.

[14] A. Delgado et al., "An Accurate Model for Seaworthy Container Vessel Stowage Planning with Ballast Tanks," Sealytix, 2012.

[15] "Stowage plan for container ships," Grokipedia. [Online]. Available: https://grokipedia.com/page/Stowage_plan_for_container_ships

[16] "Container-Ship Stowage Planning Problem," Encyclopedia.pub. [Online]. Available: https://encyclopedia.pub/entry/22494

[17] D. Pacino et al., "Fast Generation of Container Vessel Stowage Plans using mixed integer programming for optimal master planning and constraint-based slot planning," DTU Orbit, 2012.

[18] "Matheuristics for Slot Planning of Container Vessel Bays," Sealytix. [Online]. Available: https://www.sealytix.com/media/eqepwvxj/matheuristicsforslotplanningofcontainervesselbays.pdf

[19] "Models and solution algorithms for container terminal operations," DR-NTU. [Online]. Available: https://dr.ntu.edu.sg/

[20] "SAGE — A Tool for Optimal Deployments in Kubernetes Clusters," arXiv:2307.06318, 2023.

[21] "Google Autopilot cluster: unschedulable pods," Stack Overflow. [Online]. Available: https://stackoverflow.com/questions/67031113/

[22] "Practical Tips for Preventing GPU Fragmentation for Volcano Scheduler," NVIDIA Developer Blog. [Online]. Available: https://developer.nvidia.com/blog/practical-tips-for-preventing-gpu-fragmentation-for-volcano-scheduler/

[23] A. Aleinikov, "GKE Autopilot vs Standard 2026: Which Mode Should You Pick?" [Online]. Available: https://www.alekseialeinikov.com/en/blog/topics/cloud/gke-autopilot-vs-standard-2026

[24] "Autopilot Became the Default Operation Mode for Google Kubernetes Engine," InfoQ, 2023.

[25] "Auto-scaling Approaches for Cloud-native Applications: A Survey and Taxonomy," arXiv:2507.17128v1, 2025.

[26] "Kubernetes and OpenStack Orchestration for Multi-Tenant Cloud Environments: Namespace Isolation and GPU Scheduling Strategies," ResearchGate, 2024.

[27] "Software System for Container Vessel Stowage Planning," GECCO Companion, pp. 1519, 2015.

[28] "Collaborative Optimization of Vessel Stowage Planning and Yard Pickup in Automated Container Terminals," *Mathematics*, vol. 12, no. 21, p. 3387, 2024.

[29] "Literature Survey on the Container Stowage Planning Problem," arXiv:2307.07573, 2023.

[30] "Optimising Container Stowage: Minimising Relocations in Maritime Logistics," IE University. [Online]. Available: https://www.ie.edu/university/

[31] "Solving integrated problem of stowage planning with crane split by an improved genetic algorithm based on novel encoding mode," ResearchGate, 2022.

[32] "Genetic Algorithm Based Space-Optimised Arrangement of Containers and Stability in Containerships," University of Ibadan, *UIJSLICTR*, 2023.

[33] "A Genetic Algorithm for Solving a Container Storage Problem Using a Residence Time Strategy," *Studies in Informatics and Control*, vol. 26, no. 1, pp. 59–66, 2017.

[34] "Solving the Integrated Multi-Port Stowage Planning and Container Relocation Problems with a Genetic Algorithm and Simulation," *Applied Sciences*, vol. 12, no. 16, p. 8191, 2022.

[35] "Kubernetes Best Practices for Data Teams," DataExpert.io. [Online]. Available: https://www.dataexpert.io/blog/kubernetes-best-practices-data-teams

[36] "Plugins | Volcano," Volcano v1.8.2 Documentation. [Online]. Available: https://volcano.sh/docs/v1.8.2/scheduler/plugins/

[37] "Spark on Kubernetes — Gang Scheduling with YuniKorn," Cloudera Blog. [Online]. Available: https://www.cloudera.com/blog/technical/spark-on-kubernetes-gang-scheduling-with-yunikorn.html

[38] "Scheduling Group — Pods," Kubernetes Documentation. [Online]. Available: https://kubernetes.io/docs/concepts/workloads/pods/scheduling-group/

[39] "Gang scheduling, Priority scheduling, and Autoscaling for KubeRay CRDs with Kueue," Ray Documentation. [Online]. Available: https://docs.ray.io/en/latest/cluster/kubernetes/k8s-ecosystem/kueue.html

[40] "Container Security in 2026: 7 Key Components, Risks & Defenses," Checkmarx. [Online]. Available: https://checkmarx.com/learn/container-security/

[41] Q. Weng, L. Yang, Y. Yu, W. Wang, X. Tang, G. Yang, and L. Zhang, "Beware of Fragmentation: Scheduling GPU-Sharing Workloads with Fragmentation Gradient Descent," in *Proceedings of the 2023 USENIX Annual Technical Conference (USENIX ATC '23)*, Boston, MA, USA, Jul. 2023, pp. 995–1008. [Online]. Available: https://www.usenix.org/conference/atc23/presentation/weng

---

## Errata

Per `AGENTS.md`, this paper follows the repository; where the two disagree, the paper changes.

- **E-1 through E-7 (resolved 2026-09-06):** Rewrote the MSC Irina tables from commit `1ab1ad7` (`sessions/2026-09-06-solver-audit.md`) after fixing the flat I/O schema drop (`93993c6`) and per-gene mutation randomization (`1ab1ad7`).
- **E-9 (resolved 2026-12-01, issue #26 / backlog P-1):** Earlier drafts reported "All 14,258 affinity and anti-affinity constraints satisfied" on MSC Irina, and stated that early stopping never fired and `groups` could not express `min_members` or `colocate`. At `1ab1ad7` and `24ffc52`, the 14,258 affinity targets sat in an unread `pods:` block (`sessions/2026-11-01-affinity-constraints-unread.md`). §6 now reports the verified IR v1 runs with declaration-level rules in force (`096177e` and `7da3068`), §4 reflects `kuberina-forge`, IR v1 `groups`/`observed`/`gpuDevices`, relative early stopping (`24ffc52`), device-aware BFD (`006b1ab`), and capacity-safe crossover (`006b1ab`), and §7 adds the Alibaba `cluster-trace-gpu-v2023` evaluation (#24).
- **E-8 — Dangling citation in older component notes:** `inspector/README.md` and an older `CHANGELOG.md` entry cite "Appendix C.1" of this paper for the Kalena interface contract; this paper has eleven numbered sections and no appendices (tracked as backlog `D-4`).
