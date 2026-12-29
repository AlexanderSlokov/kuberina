# Kuberina: Offline Pre-Deployment Combinatorial Placement for Heterogeneous and GPU-Sharing Kubernetes Clusters

> **Author:** Dinh Tan Dung (ORCID: [0009-0003-1374-7525](https://orcid.org/0009-0003-1374-7525))
>
> **Affiliation:** Independent Researcher, Ho Chi Minh City, Vietnam
>
> **Date:** 16 December 2026 · **Preprint Version 3**

---

## Abstract

The default Kubernetes scheduler (`kube-scheduler`) binds Pods one at a time in milliseconds without knowledge of future arrivals. On heterogeneous clusters that combine multi-GPU servers, fractional GPU-sharing workloads, memory-dense nodes, and high-throughput storage, greedy online placement leaves substantial multi-resource capacity stranded. Existing runtime extensions such as Volcano, Kueue, Apache YuniKorn, and Descheduler manage admission queues or post-hoc evictions, yet they do not solve the global combinatorial packing problem before workloads reach the cluster.

We present **Kuberina**, an offline pre-deployment placement toolchain that plans entire workload snapshots before `kubectl apply`. Kuberina decouples Kubernetes manifest translation and independent verification from combinatorial optimization through a closed, unit-normalized intermediate representation (**Kuberina IR v1**). A single user-facing Go CLI (`kuberina`) converts raw manifests into IR v1 (`convert`), invokes the Rust optimization engine (`solve`), verifies every blueprint independently without sharing optimization code (`check`), and injects verified placements back as required `nodeAffinity` rules (`render`); the Rust optimization engine (`kuberina-engine`) executes DaemonSet overhead deduction (Phase 0), scale-invariant First-Fit Decreasing or device-aware Best-Fit Decreasing initialization (Phase 1), and capacity-safe Genetic Algorithm refinement with CPU-blocker eviction trades (Phase 2).

We evaluate Kuberina on two benchmarks, with every reported blueprint verified independently by `kuberina check` (proven to match the legacy Python `inspector` across all 37 recorded blueprints with zero differences):

1. **Synthetic 8-dimensional benchmark (MSC Irina: 620 nodes, 2,714 Pods, 29 declaration-level affinity and anti-affinity rules):** Kuberina places 100% of Pods with zero hard-constraint violations across all eight dimensions ($p < 10^{-4}$ against 10,000 selector-aware random trials). With disk write throughput binding at 56.8% post-DaemonSet cluster load, Kuberina consolidates the workload onto **527 of 620 nodes** ($\alpha = 1.49$ against the linear-programming lower bound of 353 nodes, reducing soft affinity violations from 1,017 to 566 in 2,727.0 s). With a 20% static burst reserve (`--headroom 20`), it places all Pods across 615 of 620 nodes ($\alpha = 1.39$ against the reserved lower bound of 441 nodes).
2. **Production GPU cluster trace (Alibaba `cluster-trace-gpu-v2023`: 1,213 GPU servers, 6,212 GPUs, 43.6% fractional `gpuMilli` Pods):** Calibrated against Alibaba's Fragmentation Gradient Descent (FGD) simulator to 0.00 percentage-point discrepancy on seed 42, Kuberina is evaluated without access to Pod arrival order in two regimes. In **pre-deployment server consolidation** at 60%, 70%, 80%, and 90% GPU demand (`unplaced = 0` across seeds 42 to 45), Kuberina Phase 1 places 100% of Pods in 31.4 to 58.0 s and frees **228.5, 237.0, 270.3, and 114.5 physical GPU servers** on average relative to online FGD. Under **130% GPU overload** across nine held-out test seeds (43 to 51, with seed 42 isolated for calibration), online FGD allocates **95.40% ± 0.08%** of cluster GPUs, Kuberina Phase 1 offline BFD allocates **97.45% ± 0.12%** in **0.61 ± 0.24 s**, and Kuberina Phase 1 + GA allocates **99.28% ± 0.04%** (`6,167.50 / 6,212` GPUs) in **1,775.3 ± 83.3 s** (uncontended 8 vCPU), quantifying the hardware capacity that batch foresight recovers above online scheduling.

---

## 1. Introduction

Kubernetes is the standard orchestration control plane for cloud-native services and distributed AI workloads [3, 21], yet its default scheduler (`kube-scheduler`) prioritizes millisecond admission latency over global packing efficiency. As Pods arrive sequentially, `kube-scheduler` filters eligible nodes, scores local heuristics, and binds each Pod irrevocably without seeing upcoming Pods or rearranging earlier placements. On heterogeneous clusters mixing 8-GPU servers, 2-GPU high-CPU nodes, fractional GPU-sharing inference tasks, and I/O-intensive services, greedy one-by-one decisions strand both host CPU and partial GPU cards [1, 5, 7, 8]. Even state-of-the-art online GPU-sharing schedulers such as Alibaba's Fragmentation Gradient Descent (FGD) [1] leave approximately 4.6% of physical GPUs unallocated under heavy overload and spread sub-capacity workloads across hundreds of extra servers because an online scheduler cannot anticipate future arrivals.

Many production deployments, however, are not arbitrary single-Pod arrivals. Release waves in GitOps repositories, scheduled batch cohorts, and full-environment rollouts present a complete manifest snapshot *before* deployment begins. Moving placement for these workloads from **online single-Pod reaction** to **offline full-snapshot planning** mirrors shore-based **Container Stowage Planning (CSPP)** in maritime logistics [13, 15, 18]: ocean carriers compute a verified vessel loading blueprint ashore before crane operations start, accounting simultaneously for compartment capacities, power plugs, ballast overhead, and cargo separation rules.

Kuberina applies this offline compiler-and-verifier model to Kubernetes as a strictly out-of-cluster command-line toolchain. It never connects to `kube-apiserver`, runs no in-cluster controller loop, and never alters a live cluster autonomously. Instead, it compiles declarative Kubernetes manifests into an auditable placement blueprint before `kubectl apply`, and links that blueprint back onto standard Kubernetes manifests via required `nodeAffinity` rules.

### Contributions

This paper makes four technical contributions:

1. **Decoupled Pre-Deployment Toolchain and Kuberina IR v1 (§4.1):** An offline compiler-and-verifier pipeline — the unified `kuberina` Go CLI (`convert`, `solve`, `check`, `render`) and the `kuberina-engine` Rust optimization core — linked by **Kuberina IR v1**, a closed, unit-normalized schema covering eight resource dimensions, discrete per-card fractional GPUs (`gpuDevices`, `gpuMilli`), Pod gang groups, optional observed usage percentiles, and deterministic feasibility exit codes.
2. **Scale-Invariant and Device-Aware Phase 1 Heuristics (§4.2):** Fast deterministic initializers that combine scale-invariant 8D First-Fit Decreasing (FFD) for general clusters with two device-aware Best-Fit Decreasing (BFD) modes for GPU-sharing fleets: binary-search prefix server consolidation under feasible demand and GPU-first residual matching under overload.
3. **Capacity-Safe Phase 2 Evolutionary Search (§4.3):** A parallel Genetic Algorithm featuring capacity-checked uniform crossover, scale-invariant relocation mutations, relative convergence stopping, and a **CPU-blocker trade operator** that evicts zero-GPU Pods exhausting host CPU alongside idle GPUs.
4. **Independent Synthetic and Production Trace Validation (§5–§6):** End-to-end verification across the 8-dimensional synthetic MSC Irina cluster (620 nodes, 2,714 Pods) and Alibaba's production `cluster-trace-gpu-v2023` benchmark (1,213 GPU servers, 6,212 GPUs, ~10,820 Pods per seed) against calibrated FGD baselines on held-out test seeds.

---

## 2. Related Work

### 2.1. Runtime Kubernetes Schedulers and Batch Queues

Several extensions augment `kube-scheduler` [21] for batch and AI workloads. **Volcano** [23] and **Apache YuniKorn** [24] provide gang scheduling, fair-share queues, and bin-packing node scoring at admission time. **Kueue** [22] manages job-level quota queueing above the default scheduler, while **Descheduler** [25] evicts running Pods post-hoc when node utilization drifts. Outside Kubernetes, **Borg** [2], **Omega** [4], and **Firmament** [6] achieve high-throughput online placement via equivalence classes, optimistic concurrency, or min-cost max-flow graph optimization.

All of these systems remain **online or reactive**: they schedule active queues at runtime or disrupt running workloads after fragmentation has already occurred. Kuberina operates upstream in CI/CD before deployment, emitting static placements enforced natively by `kube-scheduler` through standard `nodeAffinity` rules without installing custom control-plane webhooks or schedulers.

### 2.2. Multi-Dimensional Packing and GPU Cluster Scheduling

Multi-resource server assignment generalizes the NP-hard Multi-Dimensional Vector Bin Packing Problem (MDBP), which admits no polynomial-time constant-factor approximation when dimensions are treated symmetrically [10, 11, 12]. **Microsoft Tetris** [5] scores online task-machine alignment via multi-resource dot products, and **SAGE** [20] models static Kubernetes deployment tuning. For deep learning clusters, **Gandiva** [7] uses introspective time-slicing and migration, while **HiveD** [8] reserves power-of-two GPU cell affinities to prevent multi-GPU topological splitting.

For fractional GPU-sharing clusters, **Weng et al. (FGD, USENIX ATC '23)** [1] demonstrated that sub-card GPU requests (`gpuMilli < 1000`) coupled with heterogeneous host CPU-to-GPU ratios strand significant GPU capacity under Best-Fit, Dot-Product, and Packing heuristics. FGD minimizes incremental fragmentation per Pod arrival. Kuberina investigates the complementary **offline batch question**: when a release snapshot is known prior to deployment, how many physical GPU servers can be turned off at 60%–90% cluster load, and how much additional GPU capacity can multi-Pod combinatorial search recover above the online FGD frontier at 130% overload?

### 2.3. Maritime Container Stowage Planning as Architectural Motivation

The Container Stowage Planning Problem (CSPP) is NP-complete [13] and routinely solved offline before vessel loading [18]. Operations research methods decompose stowage into master bay allocation and slot-level constraint programming [15, 17], incorporate ballast water tanks [16], and apply compact-encoding genetic algorithms [14] or multi-objective evolutionary search [19]. Kuberina draws architectural inspiration from shore-based stowage workflows — subtracting fixed per-node DaemonSet overhead like ballast water and emitting a verifiable manifest blueprint akin to a BAPLIE stowage file — while omitting physical maritime mechanics (vertical stacking gravity, multi-port overstowage shifts, and hydrostatic bending moments) that have no counterpart in cluster scheduling.

### 2.4. Vertical Autoscaling and Static Burst Reserves

Runtime vertical autoscalers such as **Google Autopilot** [9] adjust container CPU and memory limits dynamically from historical consumption telemetry and rely on elastic node pools when resized Pods no longer fit. On fixed-inventory bare-metal or reserved GPU clusters where new A100/V100 servers cannot be provisioned on demand, Kuberina addresses the orthogonal spatial axis before deployment: packing against declarative `requests` while holding back a configurable static node margin (`--headroom h`) to absorb runtime burst consumption without immediate node exhaustion.

---

## 3. Problem Formulation

### 3.1. Domain Analogy and System Model

Table 1 summarizes the conceptual correspondence between offline maritime stowage and Kuberina's pre-deployment Kubernetes model.

**Table 1: Conceptual correspondence between offline container stowage and Kuberina placement.**

| Maritime Stowage Concept | Kubernetes Placement Counterpart | Kuberina Model Element |
|:---|:---|:---|
| Container volume and weight | 8D Pod resource requests | Multi-dimensional `ResourceVector` |
| Multi-plug reefer power slots | Discrete fractional GPUs (`gpuDevices`, `gpuMilli`) | Per-card capacity matching |
| Specialized reefer/deck bays | Hardware labels and taints (`nodeSelector`, `tolerations`) | Hard eligibility screening |
| Vessel ballast water | Node DaemonSets (CNI, CSI, telemetry agents) | Phase 0 capacity pre-deduction |
| Hazardous cargo separation | Pod anti-affinity preferences | Soft co-location pair penalty |
| Same-port cargo consolidation | Pod affinity preferences | Soft target co-location check |
| Longitudinal bay distribution | Availability zones and racks (`topologySpread`) | Domain skew penalty |
| Block charter bookings | Gang scheduling (`groups`: `min_members`, `colocate`) | Coupled forward checking and repair |
| Sea-margin safety reserve | Static burst reserve (`--headroom`) | Dual reserved vs. physical capacity |
| Shore-to-ship BAPLIE plan | Verified IR v1 `Blueprint` YAML | Static `nodeAffinity` manifest linking |

### 3.2. Mathematical Formulation

#### Sets and Parameters

Let $\mathcal{N} = \{n_1, \ldots, n_m\}$ denote cluster nodes and $\mathcal{P} = \{p_1, \ldots, p_k\}$ denote unrolled workload Pods after replica expansion (excluding DaemonSets $\mathcal{D} = \{d_1, \ldots, d_h\}$). Let $\mathcal{R} = \{\text{cpu}, \text{ram}, \text{gpu}, \text{storage}, \text{disk\_read}, \text{disk\_write}, \text{net\_in}, \text{net\_out}\}$ denote the eight resource dimensions. Each Pod $p_i$ declares non-negative demand $\text{req}_i^r$ on dimension $r \in \mathcal{R}$; GPU-requesting Pods additionally specify an integer card count $g_i = \text{req}_i^{\text{gpu}} \in \mathbb{N}$ and a per-card fractional share $\mu_i \in (0, 1000]$ milli-GPU (`gpuMilli`, defaulting to $1{,}000$ for whole-card requests). Optional Pod groups $\mathcal{G} = \{G_1, \ldots, G_q\}$ specify `min_members` and boolean `colocate` constraints.

Kuberina packs against Kubernetes `requests` rather than `limits`. Matching `requests` mirrors the exact admission arithmetic of `kube-scheduler` [21], guaranteeing that every feasible blueprint passes cluster admission.

#### Phase 0: DaemonSet Deduction and Headroom Scaling

For each node $n_j \in \mathcal{N}$ and constrained dimension $r \in \mathcal{R}$ (unconstrained dimensions default to $+\infty$):

$$C_j^r = C_{j,\text{raw}}^r - \sum_{d \in \mathcal{D}} \mathbf{1}[\text{eligible}(d, n_j)] \cdot \text{res}_d^r$$

DaemonSet GPU reservations reduce aggregate $C_j^{\text{gpu}}$ without occupying discrete `gpuDevices` slots. When an operator specifies `--headroom h` ($h \in [0, 100)$), the solver optimizes against reserved capacities $\tilde{C}_j^r = (1 - h/100) C_j^r$, while final hardware feasibility is verified against both $\tilde{C}_j^r$ and physical net capacities $C_j^r$.

#### Decision Variables and Admission Regimes

A candidate placement is represented as an integer chromosome $\mathbf{s} = [s_1, \ldots, s_k]$, where $s_i \in \{0, \ldots, m-1\}$ denotes the host node assigned to Pod $p_i$, or $s_i = \text{UNPLACED}$ when overload admission control is enabled:

- **Strict deployment regime (default, no `--admission`):** Every Pod must be placed ($s_i \neq \text{UNPLACED}$ for all $i$). The manifest renderer `kuberina render` accepts only feasible blueprints produced in this regime.
- **Overload benchmark regimes (`--admission free` or `--admission in-order`):** Used when total workload demand exceeds 100% of cluster capacity. `free` selects any feasible Pod subset from the static snapshot without reading arrival timestamps; `in-order` enforces the online prefix rule that no declined Pod could fit in place of a later-arriving placed Pod.

#### Hard Feasibility Constraints

A blueprint $\mathbf{s}$ is hardware-feasible if and only if:

1. **8D Node Capacity:** For every node $n_j$ and dimension $r \in \mathcal{R}$, $\sum_{i:\, s_i = j} \text{req}_i^r \le C_j^r$.
2. **Per-Device Fractional GPU Packing:** On every node $n_j$ declaring $D_j \in \mathbb{N}$ discrete GPU cards (each of capacity $1{,}000$ milli-GPU), there exists an assignment of each placed GPU Pod's $g_i$ requested cards to $g_i$ distinct physical cards on $n_j$ such that the sum of $\mu_i$ on each card does not exceed $1{,}000$ milli-GPU. As illustrated in Figure 2(a), a server with $D_j = 8$ cards each 60% utilized ($3.20$ GPUs free in aggregate, $400$ milli-GPU free per card) cannot host a Pod requesting $\mu_i = 500$ milli-GPU.
3. **Hardware Eligibility:** $s_i = j \implies \text{Selector}(p_i) \subseteq \text{Labels}(n_j) \land \text{Taints}(n_j) \subseteq \text{Tolerations}(p_i)$.
4. **Gang Cardinality and Co-location:** Every group $G \in \mathcal{G}$ places either zero Pods or at least `min_members` Pods, and when `colocate = true`, all placed members share a single node.

#### Scalarized Objective Function and Algebraic Properties

To guide evolutionary search smoothly across soft preferences, the solver minimizes:

$$\min F(\mathbf{s}) = \Phi_{\text{hard}}(\mathbf{s}) + w_{\text{node}} f_{\text{nodes}}(\mathbf{s}) + w_{\text{frag}} f_{\text{frag}}(\mathbf{s}) + w_{\text{aff}} f_{\text{aff}}(\mathbf{s}) + w_{\text{var}} f_{\text{var}}(\mathbf{s}) + w_{\text{spread}} f_{\text{spread}}(\mathbf{s}) + f_{\text{unplaced}}(\mathbf{s})$$

with default weights $w_{\text{node}} = 10$, $w_{\text{frag}} = 1$, $w_{\text{aff}} = 5$, $w_{\text{var}} = 2$, and $w_{\text{spread}} = 3$:

- **$f_{\text{nodes}}(\mathbf{s}) = \sum_{j=1}^m y_j$:** Number of active nodes ($y_j = \mathbf{1}[\exists i: s_i = j]$).
- **$f_{\text{frag}}(\mathbf{s})$:** Sum of unused finite capacities across active nodes plus partial-card stranded GPU capacity:
  $$f_{\text{frag}}(\mathbf{s}) = \sum_{j:\, y_j = 1} \sum_{r \in \mathcal{R}_c} \left(C_j^r - \sum_{i:\, s_i = j} \text{req}_i^r\right) + \sum_{j:\, y_j = 1} \text{stranded\_gpu}_j(\mathbf{s})$$
  where $\mathcal{R}_c \subseteq \mathcal{R}$ is the subset of finite-capacity dimensions and $\text{stranded\_gpu}_j(\mathbf{s})$ sums remaining milli-GPU (converted to GPU units) across partially occupied discrete cards ($0 < \text{free}_{j,d} < 1{,}000$ mGPU), penalizing fractional splits across multiple physical cards.
  *Algebraic property under full placement:* When $100\%$ of Pods are placed ($s_i \neq \text{UNPLACED}$ for all $i$), total placed demand $\sum_{i \in \mathcal{P}} \text{req}_i^r$ is invariant across all feasible assignments, so the first summation reduces algebraically to $\sum_{j=1}^m y_j (\sum_{r \in \mathcal{R}_c} C_j^r) - \text{const}$. On non-`gpuDevices` clusters, $f_{\text{frag}}$ therefore acts as a raw-capacity-weighted active-node penalty rather than an intra-node dispersion metric; relocating Pods between two already-active nodes leaves it unchanged unless an entire node is emptied ($y_j: 1 \to 0$). Because v0.4.0 sums unnormalized units (such as MB/s and GiB alongside CPU cores), this term dominates $w_{\text{aff}} f_{\text{aff}}$ on throughput-heavy instances (§5.3, §7.2).
- **$f_{\text{aff}}(\mathbf{s})$:** Count of unmet Pod `affinity` entries (no target Pod shares the host node) plus co-located `antiAffinity` Pod pairs, following Kubernetes node-domain semantics [21].
- **$f_{\text{var}}(\mathbf{s})$:** Sample variance of CPU utilization across active nodes.
- **$f_{\text{spread}}(\mathbf{s})$:** Sum of $\max(0, \text{skew} - \text{maxSkew})$ across `zone` and `rack` domains.
- **$f_{\text{unplaced}}(\mathbf{s})$:** Zero in default mode. Under `--admission`, each unplaced Pod incurs $W_{\text{pod}} + W_{\text{gpu}} \cdot \text{req}_i^{\text{gpu}}$, where $W_{\text{pod}} = 2(w_{\text{node}} + w_{\text{frag}} C_{\max})$ guarantees that placing any Pod strictly dominates emptying any node, and $W_{\text{gpu}} = 32{,}000 \cdot W_{\text{pod}}$ ensures that allocating even $0.001$ GPU ($1$ milli-GPU) strictly dominates placing zero-GPU Pods.
- **$\Phi_{\text{hard}}(\mathbf{s})$:** Large continuous penalty ($10^6$ base plus overflow, selector, gang, and admission breach surcharges). Regardless of scalar fitness, final verdict classification rejects any solution with non-zero hard violations (`exit 1` physical capacity breach, `exit 2` headroom reserve breach, `exit 0` verified feasible).

### 3.3. Combinatorial Scale and Exact MIP Intractability

Formulating Kuberina's per-device fractional GPU model directly as a Mixed-Integer Linear Program (MIP) requires binary node variables $x_{i,j} \in \{0,1\}$ for $k$ Pods across $m$ nodes together with binary card-assignment variables $z_{i,j,d} \in \{0,1\}$ across all $\sum_{j=1}^m D_j$ physical GPU cards. On a single 130%-demand Alibaba GPU trace snapshot ($k \approx 10{,}820$ Pods, $m = 1{,}213$ GPU servers, $6{,}212$ physical GPUs, ~9,376 GPU Pods), an exact MIP model instantiates $1.31 \times 10^7$ node-assignment binaries and up to $5.82 \times 10^7$ card-assignment binaries — exceeding **$7.1 \times 10^7$ binary variables** coupled by permutation symmetry across identical cards within 8-GPU servers. This combinatorial explosion motivates Kuberina's two-phase architecture: deterministic domain-specific BFD initialization in under one second followed by capacity-safe evolutionary local search.

---

## 4. Architecture and Optimization Pipeline

### 4.1. Compiler-and-Verifier Toolchain and Kuberina IR v1

![Figure 1: Kuberina offline pre-deployment toolchain and Kuberina IR v1.](paper/figures/fig1_pipeline.svg)

*Figure 1: Kuberina's offline pre-deployment pipeline. Raw Kubernetes manifests are normalized into closed Kuberina IR v1 YAML by `kuberina convert`, solved without live cluster access by `kuberina-engine`, audited independently by `kuberina check` (sharing zero code with the Rust engine), and rendered back via required `nodeAffinity` by `kuberina render`.*

As shown in Figure 1, Kuberina isolates Kubernetes manifest handling, independent verification, and combinatorial optimization across two compiled binaries:

1. **`kuberina` (Unified Go CLI and Independent Verifier):** The sole user-facing binary and the only component coupled to Kubernetes API schemas. `kuberina convert` ingests raw manifests from files, directories, or standard input (`helm template ./chart | kuberina convert -`), computes effective Pod resource requests across application containers following `kubelet` admission rules, normalizes Kubernetes quantity units (`2Ti`, `16000m`), resolves label selectors into canonical `namespace/name` identities, and emits `Infrastructure` and `Workloads` IR v1 files. `kuberina solve` invokes `kuberina-engine` and automatically runs `kuberina check` on the output `blueprint.yaml` before returning exit code `0`. `kuberina check` re-parses `Infrastructure`, `Workloads`, and `Blueprint` from scratch in Go without sharing any Rust optimization code, verifying all eight resource dimensions, exact backtracking per-card `gpuMilli` feasibility, selectors, soft affinity counts, and admission ordering, with optional HTML utilization heatmap rendering (`--html`). After team review, `kuberina render` validates blueprint feasibility metadata and injects required `nodeAffinity` expressions into the original YAML trees while preserving container images, probes, environment variables, and comments intact.
2. **`kuberina-engine` (Rust Optimization Engine):** Parses closed IR v1 schemas (rejecting unknown or legacy fields at deserialization), executes Phases 0–2, and outputs a deterministic `Blueprint` YAML artifact (`blueprint.yaml`). Elevating the verified blueprint to a version-controlled Git pull-request artifact enables platform and security teams to audit Pod co-location and stop infeasible rollouts (`exit 1` or `exit 2`) in CI before manifests reach `kube-apiserver`.

### 4.2. Phase 1: Scale-Invariant FFD and Device-Aware BFD

On general multi-dimensional clusters without discrete `gpuDevices` cards (such as MSC Irina), Phase 1 computes a scale-invariant synthetic volume for each Pod $p_i$:

$$V_i = \sum_{r \in \mathcal{R}_c} w_r \cdot \frac{\text{req}_i^r}{\max_{j \in \mathcal{N}} C_j^r}$$

Normalizing each dimension by the largest node capacity $\max_j C_j^r$ prevents large raw magnitudes (MB/s or GiB) from distorting Pod sorting relative to CPU or GPU counts. Pods are ordered by descending $V_i$ (with gang groups placed first under forward checking) and assigned via First-Fit Decreasing.

On heterogeneous GPU clusters declaring `gpuDevices`, naive volume sorting allows CPU-only Pods to land on GPU servers first and exhaust host CPU while GPUs remain idle. Moreover, server families exhibit sharply different CPU-to-GPU ratios (for example, 8-GPU nodes with ~12 CPU cores/GPU alongside 2-GPU nodes with 32–52 CPU cores/GPU in Alibaba's fleet). Phase 1 therefore dispatches to two device-aware Best-Fit Decreasing (BFD) procedures without reading Pod arrival timestamps:

- **Consolidating Device BFD (default mode, `unplaced = 0`):** Servers are sorted by descending `(gpu, cpu, ram)` capacity, and Pods are ordered with multi-GPU Pods (`devices > 1`) first followed by descending resource scarcity $\text{share}(\text{cpu}) + \text{share}(\text{ram}) + 2\,\text{share}(\text{gpu})$. The solver binary-searches the smallest prefix $K \in [1, m]$ of servers capable of hosting 100% of Pods, scoring candidate servers inside the prefix by normalized dot-product alignment (plus a $0.05$ active-server bonus) minus half the incremental per-card GPU stranding.
- **Overload Device BFD (`--admission free`):** All GPU-requesting Pods are sorted ahead of zero-GPU CPU-only Pods and matched to the feasible server and physical GPU card leaving the tightest post-placement `(card residual milli-GPU, server residual CPU)` tuple. This rule packs low-CPU whole-GPU jobs onto 8-GPU servers while preserving CPU-rich 2-GPU servers for shared fractional `gpuMilli` workloads in under one second.

### 4.3. Phase 2: Capacity-Safe Genetic Algorithm and CPU-Blocker Trades

![Figure 2: Per-device fractional GPU stranding and Phase 2 CPU-blocker trade operator.](paper/figures/fig2_gpu_stranding.svg)

*Figure 2: (a) Per-card GPU stranding: 3,200 mGPU is free in aggregate across eight cards, yet no single card can host a 500 mGPU Pod. (b) Phase 2 CPU-blocker trade operator: evicting a zero-GPU CPU-only Pod from a CPU-saturated GPU server unlocks stranded GPU cards for waiting GPU workloads.*

Initialized from the Phase 1 blueprint (`population_size = 1,024`, `tournament_size = 5`, `max_generations = 1,000` for workloads $> 500$ Pods), Phase 2 evolves candidate placements in parallel across CPU threads using deterministic per-individual PRNG streams seeded from a fixed root (`seed = 42`):

1. **Capacity-Safe Uniform Crossover:** On tightly packed clusters, blind uniform crossover overflows node capacities in roughly half of all offspring (Table 2). Kuberina's capacity-safe crossover inherits gene $i$ from parent A or B with equal probability when the chosen server fits across all eight dimensions and discrete GPU cards, tests the alternate parent next, falls back to any eligible fitting server, or marks the Pod `UNPLACED` under free admission. Every crossover child is guaranteed free of capacity breaches; fractured gangs are restored via gang repair.
2. **Forward-Checked Relocations and CPU-Blocker Eviction Trades:** Per-gene mutation probability is parameterized by expected relocations per offspring ($\mu = 4.0$, $p_m = \min(1, \mu / k)$) so mutation locality remains invariant to workload size $k$. Every `place`, `move`, and `swap` candidate is pre-screened against capacity and selector rules. Under `--admission free`, 20% of selected placed genes are unplaced to create slack, and 20% of mutated offspring execute a **CPU-blocker trade** (Figure 2b): the operator evicts one placed Pod — explicitly including **zero-GPU CPU-only Pods** that block host CPU on GPU servers — and greedily refills the freed capacity with unplaced Pods ordered by largest GPU demand and lowest CPU demand.
3. **Relative Convergence Stopping:** To prevent floating-point noise ($\sim 10^{-9}$) from exhausting the generation budget on converged instances, early stopping resets its staleness window (`200` generations) only when cumulative relative fitness improvement exceeds $10^{-4}$ ($0.01\%$).

**Table 2: Empirical capacity-breach and fitness-improvement rates across 300 operator trials on Alibaba seed 42 (1,213 nodes, 10,866 Pods).**

| Operator (300 trials from Phase 1 seed) | Unchecked GA: Capacity Breaches | Capacity-Safe GA: Capacity Breaches | Strict Fitness Improvements (from FFD / Walk) |
|:---|---:|---:|---:|
| Single-Pod `place` | 300 / 300 (100.0%) | **0 / 300 (0.0%)** | 0 / 0 |
| Single-Pod `move` | 295 / 300 (98.3%) | **0 / 300 (0.0%)** | 71 / 58 |
| Two-Pod `swap` | 179 / 300 (59.7%) | **0 / 300 (0.0%)** | 97 / 18 |
| Overload `trade` (evict + GPU refill) | 0 / 300 (0.0%) | **0 / 300 (0.0%)** | 75 / 163 |
| Uniform `crossover` | 160 / 300 (53.3%) | **0 / 300 (0.0%)** | — |

---

## 5. Evaluation I: Synthetic 8-Dimensional Benchmark (MSC Irina)

### 5.1. Benchmark Profile

Our first evaluation tests 8-dimensional vector packing, Phase 0 DaemonSet deduction, `--headroom` reserves, and declaration-level soft affinity rules on the deterministic MSC Irina benchmark (`SEED = 42`):

- **Cluster inventory (620 nodes):** 400 standard nodes (64 CPU, 256 GiB RAM), 120 memory-optimized nodes (32 CPU, 512 GiB RAM), and 100 GPU nodes (48 CPU, 192 GiB RAM, 8 whole-card GPUs), all constrained across storage capacity, disk read/write throughput, and network ingress/egress.
- **DaemonSet overhead (Phase 0):** 4 DaemonSets per node consuming 2.25 CPU, 2.75 GiB RAM, 8.5 GiB storage, 21/28 MB/s disk read/write, and 70/105 MB/s network ingress/egress.
- **Workloads and soft rules:** 2,714 Pods across 49 services (`|G| = 0` Pod groups), governed by 14 replica self-anti-affinity rules (35,232 Pod pairs), 5 cross-tier anti-affinity rules (11,440 pairs), and 10 service-chain affinity rules (674 target entries).

Post-DaemonSet cluster utilization across the eight dimensions is led by **disk write throughput at 56.8%** (194,790 / 342,640 MB/s), followed by network egress (34.8%), network ingress (32.1%), disk read (31.0%), CPU (21.9%), GPU (19.0%), storage (16.0%), and RAM (15.4%). Node consolidation on this benchmark is therefore governed by disk write bandwidth rather than CPU saturation.

### 5.2. Consolidation and Headroom Results

Table 3 compares full packing before and after enabling capacity-safe GA relocations, 20% static burst headroom (`--headroom 20`), and 10,000 selector-aware Monte Carlo random placements on an 8-vCPU Linux x86_64 host (13 GiB RAM). Every Kuberina blueprint is verified independently by `kuberina check` (matching the original Python `inspector` record with zero differences).

**Table 3: MSC Irina 8-dimensional placement results (620 nodes, 2,714 Pods, 29 affinity/anti-affinity rules).**

| Metric | Full Packing (Unchecked Moves) | Full Packing (Capacity-Safe GA) | 20% Headroom (`--headroom 20`, Unchecked) | Selector-Aware Random (10,000 trials) |
|:---|---:|---:|---:|---:|
| Pods placed | 2,714 / 2,714 (100%) | 2,714 / 2,714 (100%) | 2,714 / 2,714 (100%) | 2,714 / 2,714 |
| Hard violations (`kuberina check`, all 8 dims + selectors) | **0** | **0** | **0** | 378 min (439.6 ± 16.0) |
| Active nodes used | 540 / 620 (80 freed) | **527 / 620 (93 freed)** | 615 / 620 (5 freed) | — |
| Matched LP lower bound (`disk_write`) | 353 | 353 | 441 (reserved) | — |
| Approximation ratio ($\alpha$) | 1.5297 | **1.4929** | **1.3946** | — |
| Phase 1 FFD seed fitness | 1,587,653.13 | 1,587,653.13 | 2,311,466.13 | — |
| Final Phase 2 fitness | 1,587,391.13 | **1,518,026.65** | 2,310,768.11 | — |
| Soft affinity violations (seed $\to$ verified final) | 1,017 $\to$ 964 | 1,017 $\to$ **566** | 1,099 $\to$ 960 | — |
| Generations executed | 330 / 1,000 (early stop) | 1,000 / 1,000 | 429 / 1,000 (early stop) | — |
| Wall-clock solve time | 864.67 s | 2,726.98 s | 1,097.14 s | — |

### 5.3. Analysis of 8-Dimensional Packing Behavior

- **Verified feasibility and reserve bounds:** Independent verification confirms zero capacity overflow across all eight post-DaemonSet dimensions and zero selector violations ($p < 10^{-4}$ against 10,000 selector-aware random trials, whose best draw still incurred 378 hard violations). Enforcing `--headroom 20` expands active server usage from 540 to 615 nodes while guaranteeing at least 20% burst slack on every resource axis of every active node.
- **Effect of capacity-safe mutations:** When single-Pod moves were proposed blindly, overflowed candidates were discarded by selection and the GA halted early at generation 330 on 540 nodes (964 soft violations). Restricting `move` and `swap` proposals to capacity-feasible targets kept every offspring valid, enabling Phase 2 to empty **13 additional servers** (540 $\to$ 527, freeing 15.0% of the fleet) and resolve **398 additional soft affinity violations** (964 $\to$ 566).
- **Objective scaling observation:** Consistent with the algebraic analysis in §3.2, unnormalized throughput residuals in $f_{\text{frag}}$ contribute $99.35\%$ of scalar fitness on MSC Irina whereas $w_{\text{aff}} f_{\text{aff}}$ contributes $0.30\%$. Emptying 13 nodes lowered $f_{\text{frag}}$ from $1{,}577{,}120.0$ to $1{,}509{,}875.5$ ($\approx 5{,}173$ points per evacuated server), explaining why node evacuation dominates soft-affinity polishing under v0.4.0 default weights.

---

## 6. Evaluation II: Production GPU Trace (Alibaba `cluster-trace-gpu-v2023`)

To establish external validity on production hardware ratios and fractional GPU distributions, we evaluate Kuberina on Alibaba's public GPU cluster trace (`cluster-trace-gpu-v2023` [26]) against the scheduling baselines of **Weng et al. (USENIX ATC '23)** [1].

### 6.1. Fleet Profile, Simulator Calibration, and Protocol

Following the upstream evaluation protocol of Weng et al. [1], the GPU fleet comprises **1,213 heterogeneous GPU servers totaling 6,212 physical GPUs** (excluding 310 CPU-only nodes): 617 8-GPU servers (~12 CPU cores/GPU), 54 4-GPU servers, 518 2-GPU servers (32–52 CPU cores/GPU), and 24 1-GPU servers. The workload trace (`8,152` base Pods with zero departures) contains 1,088 zero-GPU CPU-only Pods and 7,064 GPU Pods, of which **3,078 (43.6%) request fractional shared GPUs** (`gpuMilli < 1000`, down to 50 milli-GPU) and 75 request multiple GPUs (`g_i > 1`). For each random seed (`42` through `51`), the upstream `tune = 1.3` workload sampler scales offered arrivals to **130% of cluster GPU capacity** (~8,075 GPUs across 10,766 to 10,866 Pods).

**Exact referee calibration:** Executing the upstream Go trace simulator on our 8-vCPU host with seed 42 reproduced **95.29%** GPU allocation for online `FGD` and **93.13%** for online `BestFit` at 130% offered demand — a **0.00 percentage-point difference** from the published reference tables of Weng et al. [1]. Our standalone PRNG sequence generator (`alibaba-tune-sequence`) reproduces all 43,335 logged Pod arrivals across seeds 42 to 45 Pod-for-Pod.

**Two-regime no-leakage design:** Because Kuberina solves static snapshots offline while FGD admits Pods sequentially online, we evaluate both operating regimes while stripping all Pod `arrival` timestamps from Kuberina's input:

1. **Experiment 1 — Sub-Capacity Server Consolidation (60%, 70%, 80%, and 90% GPU demand):** Both Kuberina and the online baselines receive identical feasible workload prefixes (`unplaced = 0`, 100% of Pods placed) across seeds 42 to 45. We measure active physical GPU servers required and partial-card stranded GPUs.
2. **Experiment 2 — 130% Overload Capacity Frontier:** Seed **42 is isolated strictly as the calibration seed** inspected during operator development, while **seeds 43 to 51 (`n = 9`) form the held-out test set**. We compare (i) Online FGD, (ii) Kuberina Phase 1 offline BFD (`--admission free --no-ga`), and (iii) Kuberina Phase 1 + Phase 2 GA (`--admission free`, 1,000 generations).

### 6.2. Experiment 1: Sub-Capacity Server Consolidation (60%–90% Demand)

![Figure 3: Alibaba GPU trace server consolidation and partial-device GPU stranding across 60%-90% load.](paper/figures/fig3_alibaba_consolidation.svg)

*Figure 3: Alibaba `cluster-trace-gpu-v2023` consolidation across seeds 42–45 (`unplaced = 0` for FGD, Best-Fit, and Kuberina). (a) Kuberina Phase 1 frees 114.5 to 270.3 active GPU servers compared with online FGD. (b) Concentrating Pods into 26%–29% fewer servers increases intra-node partial-card stranding at 60%–80% load, but reduces stranding by 26.0 GPUs below FGD at 90% load.*

Table 4 and Figure 3 report mean consolidation results across seeds 42 to 45 (`n = 4` for FGD, Best-Fit, and Kuberina; `n = 3`, seeds 42–44, for Random).

**Table 4: Pre-deployment GPU server consolidation on Alibaba `cluster-trace-gpu-v2023` (1,213 servers, 6,212 GPUs, seeds 42–45).**

| Offered GPU Load | Metric | FGD (Online) | Best-Fit (Online) | Random (Online, `n = 3`) | Kuberina Phase 1 (Offline) | Kuberina vs. FGD |
|:---|:---|---:|---:|---:|---:|---:|
| **60%** (~4,964 Pods) | Pods declined | 0 | 0 | 3.00 | **0** | 0 (100% placed) |
| **60%** | Active GPU servers | 776.50 ± 6.76 | 943.00 ± 1.41 | 1,209.00 ± 2.00 | **548.00 ± 2.16** | **−228.50 (−29.4%)** |
| **60%** | Stranded GPU | 174.82 | 225.07 | 459.34 | 181.32 | +6.50 GPUs |
| **70%** (~5,811 Pods) | Pods declined | 0 | 0 | 7.33 | **0** | 0 (100% placed) |
| **70%** | Active GPU servers | 902.75 ± 8.69 | 1,025.75 ± 1.26 | 1,212.00 ± 0.00 | **665.75 ± 5.12** | **−237.00 (−26.3%)** |
| **70%** | Stranded GPU | 201.12 | 259.37 | 491.62 | 278.37 | +77.25 GPUs |
| **80%** (~6,635 Pods) | Pods declined | 0 | 0 | 13.67 | **0** | 0 (100% placed) |
| **80%** | Active GPU servers | 1,028.50 ± 2.52 | 1,108.00 ± 0.82 | 1,213.00 ± 0.00 | **758.25 ± 3.86** | **−270.25 (−26.3%)** |
| **80%** | Stranded GPU | 230.06 | 296.06 | 509.74 | 283.06 | +53.00 GPUs |
| **90%** (~7,486 Pods) | Pods declined | 0 | 0 | 190.00 | **0** | 0 (100% placed) |
| **90%** | Active GPU servers | 1,155.75 ± 4.03 | 1,190.25 ± 0.50 | 1,213.00 ± 0.00 | **1,041.25 ± 0.96** | **−114.50 (−9.9%)** |
| **90%** | Stranded GPU | 259.30 | 330.05 | 498.15 | **233.30** | **−26.00 GPUs** |

**Key findings:** Across all 16 snapshots, Kuberina Phase 1 placed 100% of Pods with zero verifier violations in **31.42 s (60%), 46.91 s (70%), 50.84 s (80%), and 58.02 s (90%)** (`11` binary-search prefix probes per snapshot). Seeing the batch in advance allows Kuberina to leave **665.0, 547.3, 454.8, and 171.8 physical GPU servers completely empty** — freeing **114.5 to 270.3 more servers than online FGD** for power-down or separate dedicated clusters. At 60%–80% demand, packing Pods into 26%–29% fewer servers trades intra-server partial-card slack (+6.5 to +77.3 stranded GPUs) for whole-server evacuation; at 90% demand, Kuberina simultaneously uses **114.5 fewer servers** and leaves **26.0 fewer stranded GPUs** than FGD (`233.30` vs. `259.30`).

### 6.3. Experiment 2: 130% Overload Capacity Frontier (Held-Out Seeds 43–51)

![Figure 4: Alibaba 130% overload held-out test set allocation and Phase 2 GA convergence trajectory.](paper/figures/fig4_alibaba_overload.svg)

*Figure 4: Alibaba `cluster-trace-gpu-v2023` at 130% GPU demand across held-out test seeds 43–51 (`n = 9`). (a) Sub-second offline Phase 1 BFD recovers +2.04 percentage points over online FGD, and Phase 2 GA reaches 99.28% ± 0.04% physical GPU allocation. (b) Generation-by-generation GA trajectory extracted from the nine held-out test runs.*

Table 5 and Figure 4 report the 130% overload results, isolating calibration seed 42 from the summary statistics over held-out test seeds 43 to 51 (`n = 9`, sample standard deviation with $n - 1 = 8$).

**Table 5: Held-out 130% GPU overload evaluation on Alibaba `cluster-trace-gpu-v2023` (6,212 GPUs across 1,213 servers).**

| Seed | Split | Pods Offered | Online FGD | Kuberina Phase 1 BFD (`--no-ga`) | Kuberina Phase 1 + GA (1,000 gens) | Phase 1 Wall | Phase 1 + GA Wall | Verifier Violations |
|:---|:---|---:|---:|---:|---:|---:|---:|---:|
| `42` | Calibration | 10,866 | 95.29% | 97.30% (6,044.07 GPUs) | 99.24% (6,164.57 GPUs) | 0.57 s | 1,759.40 s | 0 |
| `43` | Held-out test | 10,793 | 95.32% | 97.46% (6,054.08 GPUs) | 99.31% (6,168.90 GPUs) | 0.52 s | 1,641.31 s | 0 |
| `44` | Held-out test | 10,863 | 95.44% | 97.25% (6,041.07 GPUs) | 99.21% (6,162.90 GPUs) | 0.46 s | 1,752.14 s | 0 |
| `45` | Held-out test | 10,813 | 95.48% | 97.50% (6,056.40 GPUs) | 99.30% (6,168.75 GPUs) | 0.50 s | 1,792.74 s | 0 |
| `46` | Held-out test | 10,814 | 95.49% | 97.47% (6,054.62 GPUs) | 99.30% (6,168.49 GPUs) | 0.53 s | 1,733.94 s | 0 |
| `47` | Held-out test | 10,831 | 95.27% | 97.26% (6,041.79 GPUs) | 99.21% (6,162.87 GPUs) | 0.48 s | 1,748.80 s | 0 |
| `48` | Held-out test | 10,805 | 95.37% | 97.41% (6,051.04 GPUs) | 99.31% (6,169.03 GPUs) | 0.46 s | 1,754.79 s | 0 |
| `49` | Held-out test | 10,835 | 95.47% | 97.53% (6,058.56 GPUs) | 99.28% (6,167.10 GPUs) | 0.46 s | 1,860.43 s | 0 |
| `50` | Held-out test | 10,766 | 95.35% | 97.63% (6,064.79 GPUs) | 99.31% (6,169.42 GPUs) | 1.03 s | 3,726.38 s* | 0 |
| `51` | Held-out test | 10,859 | 95.43% | 97.51% (6,057.14 GPUs) | 99.32% (6,170.02 GPUs) | 1.03 s | 1,918.25 s | 0 |
| **Mean ± SD (`43`–`51`)** | **Test (`n = 9`)** | **10,820** | **95.40% ± 0.08%** | **97.45% ± 0.12%** (`6,053.28` GPUs) | **99.28% ± 0.04%** (`6,167.50` GPUs) | **0.61 ± 0.24 s** | **1,992.1 ± 655.1 s** (`1,775.3 ± 83.3 s`*) | **0 / 20** |

*\*During seed 50, a concurrent worker briefly shared the 8-vCPU host (`3,726.38 s`); across the 8 uncontended test seeds, Phase 1 + GA required `1,775.30 ± 83.25 s` (~29.6 minutes), and an uncontended run of seed 50 produced the identical `6,169.42` GPUs (`7,395` Pods), confirming thread-schedule determinism.*

**Analysis of the 130% overload frontier:**

1. **Zero calibration leakage and arrival-order independence:** Held-out test performance (`97.45%` Phase 1, `99.28%` Phase 1 + GA) matches and slightly exceeds calibration seed 42 (`97.30%`, `99.24%`). Removing `arrival` fields from `seed42` produces a byte-for-byte identical 463,362-byte blueprint.
2. **Additive contribution of both solver phases:** Phase 1 device-aware BFD recovers **+2.04 percentage points (+126.9 physical GPUs)** above online FGD in **0.61 s** by steering whole-GPU low-CPU Pods onto 8-GPU servers before placing CPU-only Pods. Phase 2 GA then recovers an additional **+1.84 percentage points (+114.2 physical GPUs)** via capacity-safe crossover, CPU-blocker eviction trades, and fractional `gpuMilli` pairing — packing **6,167.50 of 6,212 GPUs (99.28%)** and leaving only **44.50 GPUs unallocated** across 1,213 heterogeneous servers.
3. **Strict scope boundary (offline snapshot vs. online arrival order):** This +3.88 percentage-point gain (+241.1 GPUs) quantifies the value of **batching workloads into a pre-deployment snapshot**, not a replacement for online Pod-by-Pod scheduling. When constrained to admit a strict arrival-order prefix without skipping blocking Pods (`--admission in-order`), online FGD reached arrival index 7,885 before its first rejection on seed 42, outperforming both Kuberina's in-order walk (index 7,775) and arrival-prefix GA (indices 7,537–7,666), while Phase 2 GA requires ~29.6 minutes per 10,820-Pod overload solve. Kuberina is therefore a pre-deployment batch capacity planner rather than a real-time admission scheduler.

---

## 7. Discussion and Limitations

### 7.1. Declarative Requests vs. Runtime Consumption

Packing against declarative `requests` aligns Kuberina's feasibility proof with `kube-scheduler` admission rules, meaning that "zero hard violations" applies to reserved cluster capacity rather than transient runtime bursts from overcommitted Pods. Operators bound runtime burst risk today via `--headroom` (§5.2). Although Kuberina IR v1 already defines an optional `observed` telemetry schema (`p50`, `p95`, `p99`, and `peak` resource vectors), packing directly against historical percentiles alters cluster admission guarantees and is deferred to future production telemetry studies.

### 7.2. Current v0.5.0 Engineering Boundaries

To keep every claim aligned with the verified v0.5.0 codebase, we record four engineering boundaries explicitly:

1. **Unnormalized multi-resource residuals in $f_{\text{frag}}$:** On non-`gpuDevices` clusters under full placement, $f_{\text{frag}}$ acts as an unnormalized capacity-weighted active-node cost (§3.2), causing MB/s throughput magnitudes to outweigh soft affinity weights ($w_{\text{aff}} = 5$) on MSC Irina and lacking a dedicated coordinated whole-node evacuation operator.
2. **No multi-Pod gangs in current cluster-scale benchmarks (`|G| = 0`):** While IR v1 and `kuberina-engine` implement `groups` (`min_members`, `colocate`, forward checking, and gang repair) verified by unit tests, neither MSC Irina nor Alibaba `openb_pod_list_default` contains multi-Pod gangs, leaving thousand-Pod gang stress testing to future work.
3. **Topology spread domain keys:** `kuberina-engine` currently evaluates `zone` and `rack` spread keys and assigns zero skew penalty to unmapped standard keys such as `topology.kubernetes.io/zone` emitted by `kuberina convert`.
4. **String-hashed affinity evaluation cost:** Rebuilding string identity lookup tables accounts for 8.96 ms of the 12.31 ms per-evaluation runtime on dense affinity graphs (MSC Irina); pre-resolving target strings into integer Pod indices at load time will substantially reduce Phase 2 wall-clock time.

---

## 8. Conclusion and Future Work

We presented Kuberina, an offline pre-deployment placement toolchain for heterogeneous and GPU-sharing Kubernetes clusters. By separating Kubernetes manifest translation and zero-shared-code verification (`kuberina`) from two-phase combinatorial optimization (`kuberina-engine`) across Kuberina IR v1, Kuberina turns cluster placement into a deterministic, auditable pre-deployment engineering artifact without modifying the live Kubernetes control plane.

Across both the 8-dimensional synthetic MSC Irina benchmark (620 nodes, 2,714 Pods) and Alibaba's production GPU cluster trace (1,213 GPU servers, 6,212 GPUs), every blueprint emitted by Kuberina satisfies 100% of hard vector capacity, per-card fractional GPU, and selector constraints under independent verification. On the Alibaba trace, pre-deployment snapshot foresight frees **114.5 to 270.3 physical GPU servers** at 60%–90% load (`unplaced = 0`) and raises 130%-overload GPU allocation from **95.40% ± 0.08%** (online FGD) to **97.45% ± 0.12%** in **0.61 s** (Phase 1 BFD) and **99.28% ± 0.04%** in **29.6 minutes** (Phase 1 + GA) across nine held-out test seeds.

**Future work** targets (1) dimensionless range-normalized objective weights and coordinated node-evacuation mutations, (2) integer-indexed affinity lookups and full Kubernetes topology-key mapping, (3) thousand-Pod distributed training gang benchmarks (`64–256` GPUs), and (4) empirical evaluation of `p95`/`p99` observed-usage packing on production telemetry.

---

## 9. Artifact Availability and Reproducibility

All source code (`cli/`, `engine/`, `bench/`, `research/`), Kuberina IR v1 specifications (`docs/references/ir-v1.md`), figure-generation scripts (`docs/references/paper/`), synthetic datasets, raw benchmark logs (`docs/plans/benchmarks/`), and provenance session records (`docs/references/sessions/`) are openly available under the **GNU Affero General Public License v3.0 (AGPLv3)** at [https://github.com/AlexanderSlokov/kuberina](https://github.com/AlexanderSlokov/kuberina) and archived on Zenodo under Concept DOI [10.5281/zenodo.21582491](https://doi.org/10.5281/zenodo.21582491) (resolving to the latest version). Table 6 maps each empirical result in this paper to its exact repository provenance.

**Table 6: Reproducibility mapping from reported tables and figures to repository commits and session records.**

| Paper Section / Artifact | Measured Commit(s) | Upstream Dataset / Simulator Commit | Provenance Session Record |
|:---|:---|:---|:---|
| Table 2 (GA operator breach rates) | `7da3068` | Alibaba seed 42 (`3858992c`) | `docs/references/sessions/2026-11-08-ga-moves-within-capacity.md` |
| Table 3 (MSC Irina 8D packing & headroom) | `096177e`, `7da3068` | `engine/testdata/irina_*.yaml` | `2026-11-01-irina-with-affinity.md`, `2026-11-08-ga-moves-within-capacity.md`, `2026-12-15-paper-v2-audit.md` |
| §6.1 (Alibaba FGD referee calibration) | `c15a04c` | `alibaba/clusterdata` (`3858992c`), `hkust-adsl` (`8f3d6417`) | `docs/references/sessions/2026-10-31-fgd-simulator-calibration.md` |
| Table 4 & Figure 3 (Alibaba 60%–90% consolidation) | `f4a8a88` (`engine` `006b1ab`) | Alibaba seeds 42–45 (`arrival` stripped) | `docs/references/sessions/2026-11-29-alibaba-node-consolidation.md` |
| Table 5 & Figure 4 (Alibaba 130% overload, seeds 42 & 43–51) | `6775cc4`, `480d16b`, `cdf532e` (`engine` `006b1ab`) | Alibaba seeds 42 (cal.) & 43–51 (test) | `docs/references/sessions/2026-12-01-alibaba-overload-ceiling.md` |
| §6.3 item 3 (Strict arrival-order prefix cross-check) | `a0028f0` | Alibaba seed 42 (`--admission in-order`) | `docs/references/sessions/2026-11-28-e1-cross-check-ga.md` |
| §4.1 (Go `kuberina check` 37-blueprint parity) | `v0.5.0` | MSC Irina + all 36 Alibaba blueprints | `docs/references/sessions/2026-12-29-go-verifier-parity.md` |

---

## Author Contributions and Acknowledgments

**Author Contributions:** Dinh Tan Dung conceived the system architecture, formulated the mathematical model and experimental design (including the no-leakage two-regime Alibaba trace evaluation protocol), audited all empirical measurements and independent verifier outputs, and authored and revised the manuscript, assuming full scientific accountability for all reported claims.

**Declaration of AI-Assisted Tooling:** In accordance with ACM and IEEE disclosure standards for generative AI technologies, the author acknowledges Anthropic Claude and Google Gemini as software engineering and research automation assistants used under direct human specification and verification to implement Rust (`kuberina-engine`), Go (`kuberina`), and Python (`bench/`) components, execute benchmark harnesses, and assist with paper editing and LaTeX typesetting.

**Revision Note (Preprint Versions 1 $\to$ 3):** Version 2 ([DOI: 10.5281/zenodo.25247440](https://doi.org/10.5281/zenodo.25247440)) superseded the initial Zenodo v1 draft ([DOI: 10.5281/zenodo.21582492](https://doi.org/10.5281/zenodo.21582492)) to reflect Kuberina v0.4.0: (i) introducing the three-component Kuberina IR v1 toolchain (`kuberina-forge`, `kuberina-solver`, `inspector`), (ii) correcting the MSC Irina evaluation (§5) after resolving a legacy flat-schema bug in which v1's 14,258 Pod-level affinity entries went unread, verifying all blueprints — including the capacity-safe GA run (`7da3068`) — via `inspector`, (iii) adding per-card fractional GPU modeling (`gpuDevices`, `gpuMilli`), device-aware BFD, capacity-safe crossover, and CPU-blocker eviction trades, and (iv) adding the two-regime production trace evaluation on Alibaba `cluster-trace-gpu-v2023` (§6). Version 3 removes the version-specific DOI from the title block and standardizes archival references on the permanent Zenodo Concept DOI ([10.5281/zenodo.21582491](https://doi.org/10.5281/zenodo.21582491)) alongside the v1 and v2 version identifiers.

---

## References

[1] Q. Weng, L. Yang, Y. Yu, W. Wang, X. Tang, G. Yang, and L. Zhang, "Beware of Fragmentation: Scheduling GPU-Sharing Workloads with Fragmentation Gradient Descent," in *Proc. USENIX Annual Technical Conference (USENIX ATC '23)*, Boston, MA, USA, Jul. 2023, pp. 995–1008.

[2] A. Verma, L. Pedrosa, M. Korupolu, D. Oppenheimer, E. Tune, and J. Wilkes, "Large-Scale Cluster Management at Google with Borg," in *Proc. 10th European Conference on Computer Systems (EuroSys '15)*, Bordeaux, France, Apr. 2015, Art. no. 18, pp. 1–17, doi: 10.1145/2741948.2741964.

[3] B. Burns, B. Grant, D. Oppenheimer, E. Brewer, and J. Wilkes, "Borg, Omega, and Kubernetes," *Communications of the ACM*, vol. 59, no. 5, pp. 50–57, May 2016, doi: 10.1145/2890784.

[4] M. Schwarzkopf, A. Konwinski, M. Abd-El-Malek, and J. Wilkes, "Omega: Flexible, Scalable Schedulers for Large Compute Clusters," in *Proc. 8th ACM European Conference on Computer Systems (EuroSys '13)*, Prague, Czech Republic, Apr. 2013, pp. 351–364, doi: 10.1145/2465351.2465386.

[5] R. Grandl, G. Ananthanarayanan, S. Kandula, S. Rao, and A. Akella, "Multi-Resource Packing for Cluster Schedulers," in *Proc. ACM SIGCOMM 2014 Conference (SIGCOMM '14)*, Chicago, IL, USA, Aug. 2014, pp. 455–466, doi: 10.1145/2619239.2626334.

[6] I. Gog, M. Schwarzkopf, A. Gleave, R. N. M. Watson, and S. Hand, "Firmament: Fast, Centralized Cluster Scheduling at Scale," in *Proc. 12th USENIX Symposium on Operating Systems Design and Implementation (OSDI '16)*, Savannah, GA, USA, Nov. 2016, pp. 99–115.

[7] W. Xiao et al., "Gandiva: Introspective Cluster Scheduling for Deep Learning," in *Proc. 13th USENIX Symposium on Operating Systems Design and Implementation (OSDI '18)*, Carlsbad, CA, USA, Oct. 2018, pp. 595–610.

[8] H. Zhao et al., "HiveD: Sharing a GPU Cluster for Deep Learning with Guarantees," in *Proc. 14th USENIX Symposium on Operating Systems Design and Implementation (OSDI '20)*, Nov. 2020, pp. 515–532.

[9] K. Rządca et al., "Autopilot: Workload Autoscaling at Google," in *Proc. 15th European Conference on Computer Systems (EuroSys '20)*, Heraklion, Greece, Apr. 2020, Art. no. 16, pp. 1–16, doi: 10.1145/3342195.3387524.

[10] C. Chekuri and S. Khanna, "On Multi-Dimensional Packing Problems," *SIAM Journal on Computing*, vol. 33, no. 4, pp. 837–851, 2004, doi: 10.1137/S0097539799356265.

[11] M. R. Garey and D. S. Johnson, *Computers and Intractability: A Guide to the Theory of NP-Completeness*. San Francisco, CA, USA: W. H. Freeman, 1979.

[12] R. Panigrahy, K. Talwar, L. Uyeda, and U. Wieder, "Heuristics for Vector Bin Packing," Microsoft Research, Tech. Rep. MSR-TR-2011-84, 2011.

[13] M. Avriel, M. Penn, N. Shpirer, and S. Witteboon, "Stowage Planning for Container Ships to Reduce the Number of Shifts," *Annals of Operations Research*, vol. 76, pp. 55–71, 1998, doi: 10.1023/A:1018956823693.

[14] O. Dubrovsky, G. Levitin, and M. Penn, "A Genetic Algorithm with a Compact Solution Encoding for the Container Ship Stowage Problem," *Journal of Heuristics*, vol. 8, no. 6, pp. 585–599, Nov. 2002, doi: 10.1023/A:1020373709350.

[15] D. Pacino, A. Delgado, R. M. Jensen, and T. Bebbington, "Fast Generation of Near-Optimal Plans for Eco-Efficient Stowage of Large Container Vessels," in *Computational Logistics (ICCL 2011)*, Lecture Notes in Computer Science, vol. 6971. Berlin, Heidelberg: Springer, 2011, pp. 286–301, doi: 10.1007/978-3-642-24264-9_22.

[16] D. Pacino, A. Delgado, R. M. Jensen, and T. Bebbington, "An Accurate Model for Seaworthy Container Vessel Stowage Planning with Ballast Tanks," in *Computational Logistics (ICCL 2012)*, Lecture Notes in Computer Science, vol. 7555. Berlin, Heidelberg: Springer, 2012, pp. 17–32, doi: 10.1007/978-3-642-33587-7_2.

[17] A. Delgado, R. M. Jensen, K. Janstrup, T. H. Rose, and K. H. Andersen, "A Constraint Programming Model for Fast Optimal Stowage of Container Vessel Bays," *European Journal of Operational Research*, vol. 220, no. 1, pp. 251–261, Jul. 2012, doi: 10.1016/j.ejor.2012.01.028.

[18] J. van Twiller, A. Sivertsen, D. Pacino, and R. M. Jensen, "Literature Survey on the Container Stowage Planning Problem," *arXiv preprint arXiv:2307.07573*, 2023.

[19] Y. Wang, G. Shi, and K. Hirayama, "Many-Objective Container Stowage Optimization Based on Improved NSGA-III," *Journal of Marine Science and Engineering*, vol. 10, no. 4, Art. no. 517, Apr. 2022, doi: 10.3390/jmse10040517.

[20] V.-I. Luca and M. Eraşcu, "SAGE — A Tool for Optimal Deployments in Kubernetes Clusters," *arXiv preprint arXiv:2307.06318*, 2023.

[21] Kubernetes Authors, "Kubernetes Scheduling Framework, Node Affinity, and Pod Topology Spread Constraints Specification," 2026. [Online]. Available: https://kubernetes.io/docs/concepts/scheduling-eviction/

[22] Kubernetes SIG Scheduling, "Kueue: Kubernetes-Native Job Queueing and Quota Management," 2026. [Online]. Available: https://kueue.sigs.k8s.io/

[23] CNCF Volcano Authors, "Volcano: A Cloud-Native Batch Scheduling System for Compute-Intensive Workloads," 2026. [Online]. Available: https://volcano.sh/

[24] Apache Software Foundation, "Apache YuniKorn: Universal Resource Scheduler for Kubernetes," 2026. [Online]. Available: https://yunikorn.apache.org/

[25] Kubernetes SIG Scheduling, "Descheduler for Kubernetes," 2026. [Online]. Available: https://github.com/kubernetes-sigs/descheduler

[26] Alibaba Group, "Alibaba Cluster Trace Program: `cluster-trace-gpu-v2023`," 2023. [Online]. Available: https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2023
