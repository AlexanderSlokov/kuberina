# Changelog

All notable changes to the Kuberina project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **OR-Tools `CP-SAT` and `POP + CP-SAT` offline baseline suite (`B-4` partial,
  `bench/cpsat/`, `Makefile`, `bench/README.md`,
  `docs/references/sessions/2027-01-01-b4-cpsat-baselines.md`).** Added symmetry-broken
  monolithic `CP-SAT` (with whole-GPU vs fractional-GPU card decomposition, compact
  declaration-level anti-affinity, `--hint-blueprint`, and `--verify-blueprint`) and
  wave-budgeted `POP + CP-SAT` (with `prior_assignment` gang locking and residual size
  guards), isolated subprocess RSS tracking, and `1 s–300 s` measurements across
  5-seed `sub50`, `sub100`, gang-enabled MSC Irina (`620` nodes, `2,722` Pods), and full
  Alibaba `seed 42` (`1,213` nodes, `6,212` GPUs, `10,866` Pods).
- **Per-node memory `requests`-vs-`usage` divergence in `kuberina check --html` (`K-1`,
  `cli/internal/check/divergence.go`, `cli/internal/check/html.go`).** Added a per-node
  `requests`-vs-`usage` divergence display alongside the utilization heatmap in
  `kuberina check --html` ([#13](https://github.com/AlexanderSlokov/kuberina/issues/13),
  [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)). When no workload declares
  `usage`, all HTML and console outputs remain byte-for-byte identical.
- **Memory packing forwarding and independent verification in `kuberina` (`M-3`,
  `cli/internal/ir/`, `cli/internal/solve/`, `cli/internal/check/memory.go`,
  `cli/cmd/kuberina/`, `README.md`, `docs/references/ir-v1.md` §4,
  `docs/references/sessions/2027-01-01-m3-memory-packing.md`).** Forwarded
  `--pack-memory-by` in `kuberina solve`, added `--pack-memory-by` and independent
  per-Pod memory packing and per-node `memoryLimits` verification in `kuberina check`,
  updated `--headroom` help text and documentation, and recorded 16-Pod fixture and MSC
  Irina checks (closes [#29](https://github.com/AlexanderSlokov/kuberina/issues/29)).
- **Pod group enforcement, verification, and MSC Irina gangs (`B-2`,
  `engine/src/gangs.rs`, `engine/src/gang_packing.rs`, `engine/src/gang_ga.rs`,
  `cli/internal/check/gangs.go`, `bench/gen_irina_testdata.py`,
  `docs/references/sessions/2027-01-01-b2-irina-gangs.md`).** Added Pod group
  `min_members`, `colocate`, and `group.nodeSelector` enforcement in `kuberina-engine` and
  independent verification in `kuberina check`, added 4 Pod groups (`2,722` Pods total) to
  the MSC Irina benchmark dataset, and recorded updated FFD and GA baselines with zero
  hard constraint violations ([#9](https://github.com/AlexanderSlokov/kuberina/issues/9)).
- **Indexed and delta fitness evaluation in `kuberina-engine` (`S-1`,
  `engine/src/fitness_index.rs`, `engine/src/fitness_delta.rs`,
  `docs/references/sessions/2027-01-01-s1-indexed-fitness.md`).** Resolved affinity and
  anti-affinity targets to integer Pod indices at load time and pre-indexed topology
  spread groups in `O(|N| + |P|)`. On pre-`B-2` MSC Irina, `compute_fitness` dropped from
  `6.329 ms/call` to `0.173 ms/call` and Phase 2 GA time dropped from `1,277.02 s` to
  `46.15 s` (full) and from `1,253.50 s` to `50.84 s` (`--headroom 20`) with exact
  fitness parity.
- **Standard Kubernetes `topologyKey` scoring and skew reporting (`K-2`,
  `docs/references/ir-v1.md` §3.1.2, `engine/src/spread.rs`, `cli/internal/check/spread.go`).**
  Added support for `topology.kubernetes.io/zone`, `topology.kubernetes.io/rack`,
  `kuberina.io/rack`, `kubernetes.io/hostname`, and arbitrary node labels in both
  `kuberina-engine` and `kuberina check`, and rejected empty `topologyKey` values at load
  time.
- **Memory packing modes and per-node memory-limit reporting in `kuberina-engine` (`M-2`,
  `engine/src/memory_pack.rs`, `engine/src/blueprint_yaml.rs`).** Added
  `--pack-memory-by request | usage-p99 | usage-peak | limit`, per-node `memoryLimits`
  sums and `overcommitted` flags in `blueprint.yaml`, overcommit warnings in console
  output, and updated `--headroom --help` text stating that `--headroom` reserves
  capacity for growth and does not prevent OOM kills.
- **Optional `limits.ram` in Kuberina IR v1 and `kuberina convert` (`M-1`,
  `docs/references/ir-v1.md`, `cli/internal/ir/`, `cli/internal/convert/`).** Added
  `limits.ram` on workload declarations, summed non-init container `resources.limits.memory`
  values in `kuberina convert`, and preserved explicit `limits: { ram: 0 }` on round-trip.
- **Accepted [ADR-0004](docs/explanation/adr/0004-offline-cp-sat-baselines-and-btrplace-contingency.md)
  for `v0.6.0` offline `OR-Tools CP-SAT` baselines and `v0.7.0` `BtrPlace` contingency**
  (`ROADMAP.md`, `BACKLOG.md`). Scheduled symmetry-broken monolithic `CP-SAT` (sub-cluster
  exact oracle and full-cluster scaling test) and `POP + CP-SAT` (SOSP '21 partitioned
  parallel baseline) for `v0.6.0` (`B-4`, `P-3`), and reserved `BtrPlace` for the `v0.7.0`
  transition-planning paper and IEEE peer-review novelty contingency.

### Changed
- **Renamed `observed` to `usage` outright in Kuberina IR v1, `cli/internal/ir/`, and
  `kuberina-engine` (`M-1`, `M-2`, `docs/references/ir-v1.md`, `cli/internal/ir/`,
  `engine/src/parser.rs`).** Removed the `observed` field name with no alias so
  unknown-field checks reject `observed` and name it.
- **Resequenced post-`v0.6.0` milestones in [`ROADMAP.md`](ROADMAP.md) and
  [RFC-0001](docs/explanation/rfc/0001-search-engines-and-transition-plans.md).** Moved
  safe workload transition planning (`Blueprint A` → `Blueprint B`) to `v0.7.0` so all
  Day-1 and Day-2 IR v1 fields settle before the `v1.0.0` GA contract freeze
  ([ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md)), and moved
  distributed gRPC transport and non-Kubernetes adapters to `v1.x` post-GA.

## [0.5.0] - 2026-12-29

### Added
- **Unified `kuberina` Go CLI with `solve`, `check`, and `version` commands**
  ([RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md), C-2, C-3, C-5).
  `kuberina solve` locates and invokes `kuberina-engine` (`--engine`, `KUBERINA_ENGINE`,
  sibling binary, or `PATH`), forwards `--no-color`, and automatically runs independent
  Go verification (`cli/internal/check`) before exiting `0`. `kuberina check` verifies
  Phase 0 DaemonSet subtraction, 8-dimension capacity, `nodeSelector`, exhaustive memoized
  `gpuDevices` packing, Kubernetes-semantics affinity, and `in-order`/`free` admission,
  with optional ASD-STE100 HTML heatmap generation (`--html`). Both `kuberina --version`
  and `kuberina-engine --version` now report `0.5.0`.
- **Strict IR v1 conformance reader in `cli/internal/ir`** (C-2). Distinguishes omitted
  unconstrained node capacities (`+Inf`) from explicit `0.0`, parses `arrival`, accepts
  full IR v1 Kubernetes quantity notation (`IRMemory`, `IRThroughput`, `CPU`), and enforces
  `KnownFields(true)` across `Infrastructure`, `Workloads`, and `Blueprint`.
- **37-blueprint verifier parity record (`docs/references/sessions/2026-12-29-go-verifier-parity.md`)**
  (C-4). `bin/kuberina check` matches the retired Python `inspector/inspector.py` with
  zero differences across MSC Irina (`7da3068`, `566` soft affinity violations), all 16
  Alibaba consolidation blueprints, and all 20 Alibaba overload blueprints while running
  `5x` to `13x` faster with no Python dependency.
- **Reproducible vector figure pipeline and two-column LaTeX source for White Paper v2**
  (`docs/references/paper/`, `Makefile` targets `paper-figures` and `paper-test`). Four
  publication vector figures (`.pdf` and `.svg`) build directly from the recorded v0.4.0
  Alibaba GPU trace logs and compile into [`docs/references/PAPER.pdf`](docs/references/PAPER.pdf).
- **Independent `inspector.py` verification record for the `7da3068` MSC Irina blueprint**
  (`docs/references/sessions/2026-12-15-paper-v2-audit.md`). The validator confirms 0 hard
  violations across all eight resource dimensions and selectors and 566 soft affinity
  violations, matching the solver scorecard.
- **Accepted [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md) for the
  unified `kuberina` Go CLI, Go verifier port, `kuberina-engine` rename, and ASD-STE100
  software text rule** (`ROADMAP.md`, `BACKLOG.md`, `AGENTS.md`). All user-facing CLI
  output, `--help` strings, logs, and docstrings now follow ASD-STE100, with maritime
  analogies restricted to `README.md` and `docs/references/PAPER.md`.
- **Accepted and rewrote [RFC-0001](docs/explanation/rfc/0001-search-engines-and-transition-plans.md)
  in ASD-STE100** (`ROADMAP.md`, `TODO.md`). Simulated Annealing enters `ROADMAP.md`
  (`v0.6.0`) as a selectable Phase 2 search engine alongside the Genetic Algorithm,
  two-tier node-pool grouping is parked, and safe workload transition planning
  (`Blueprint A` → `Blueprint B`) enters `ROADMAP.md` for `v0.8.0` after interface
  stabilization.

### Changed
- **Updated user documentation, ADR index, and White Paper to the `v0.5.0` toolchain**
  (D-5, P-2). Updated `README.md`, `docs/tutorials/plan-your-first-cluster.md`,
  `docs/references/ir-v1.md`, `docs/explanation/adr/README.md`, `docs/references/PAPER.md`,
  `docs/references/paper/main.tex`, `docs/references/paper/fig_pipeline.py`, and
  `docs/references/PAPER.pdf` for `kuberina` (`convert`, `solve`, `check`, `render`),
  `kuberina-engine`, and `blueprint.yaml`.
- **Modularized `engine/src/main.rs` and `engine/src/console_report.rs`** into
  `engine/src/headroom.rs` and `engine/src/verdict.rs` so every engine source file stays
  under 500 lines.
- **Adopted Terraform-style terminal summaries with automatic TTY ANSI colors and
  `--no-color` (`NO_COLOR`) support across `kuberina` and `kuberina-engine`**
  (`cli/internal/termstyle/`, `engine/src/terminal_style.rs`, `engine/src/console_report.rs`).
  Console output now shows only placed nodes, non-zero warnings or constraint breaches,
  saved file paths, and next-step commands, disabling ANSI escape codes automatically on
  pipes, files, and `--no-color`.
- **Renamed `forge/` to `cli/` (`bin/kuberina`) with ASD-STE100 subcommands `convert` and
  `render`, and moved `alibaba-tune-sequence` to `bench/alibaba/`**
  ([RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md), B-3, C-1).
  Operators now run `kuberina convert` and `kuberina render` from one user-facing CLI
  while benchmark helpers live under `bench/`.
- **Renamed `solver/` to `engine/` (`kuberina-engine`), replaced the `plan` subcommand
  with flat flags (`--out blueprint.yaml`), and rewrote engine CLI output to ASD-STE100**
  ([RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md), E-1). The Rust
  optimization engine writes `blueprint.yaml` without maritime metaphors and preserves
  MSC Irina FFD seed fitness to the last digit.
- **Recorded the `requests`-based packing rule and runtime burst behavior in
  [`docs/DESIGN.md`](docs/DESIGN.md) §5**
  ([#10](https://github.com/AlexanderSlokov/kuberina/issues/10), D-2). Kuberina packs Pods
  against `requests` so every feasible blueprint obeys `kube-scheduler` admission rules,
  while `--headroom` keeps node capacity free for runtime bursts and cluster growth.
- **Academic preprint v2 and v3 updates of [`docs/references/PAPER.md`](docs/references/PAPER.md)
  and [`docs/references/PAPER.pdf`](docs/references/PAPER.pdf)** (Zenodo Concept DOI
  `10.5281/zenodo.21582491`; v2 DOI `10.5281/zenodo.25247440`). Replaced non-scholarly web
  links with 26 peer-reviewed and primary specification citations, added the algebraic
  analysis of `f_frag` and the exact MIP variable-scale boundary (`> 7.1 × 10^7` binary
  variables), removed internal file-log jargon from the prose, embedded the four SVG vector
  figures, updated authorship and revision disclosures to ACM/IEEE standards, and removed the
  version-specific DOI from the paper header in v3.

### Removed
- **Python `inspector/` directory** (C-4). Independent verification and HTML heatmap
  generation now ship natively inside `kuberina check`, removing Python and `uv` from all
  operator workflows. `bench/alibaba/consolidation_eval.py`, `bench/alibaba/overload_eval.py`,
  and `Makefile` now run `bin/kuberina check`, and `bench/ir_workloads.py` keeps
  `bench/mathematical_proof.py` self-contained.
- **Kalena interoperability milestone (`ROADMAP.md` Phase 3) and stale `Appendix C.1`
  citations** (`ROADMAP.md`, `BACKLOG.md`, `docs/references/ir-v1.md`, `ADR-0001`,
  `ADR-0002`; closes D-4). Kalena moved to a different project scope and is no longer a
  runtime cluster resource manager.

## [0.4.0] - 2026-12-02

### Added
- **Offline snapshot planning reaches 99.28% ± 0.04% GPU allocation at 130% demand on the
  Alibaba GPU trace** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-15).
  On nine independent test seeds (`43` to `51`, with seed `42` isolated for calibration) on
  1,213 GPU servers and 6,212 GPUs without reading `arrival`, published online FGD places
  `95.40% ± 0.08%` of cluster GPUs, Kuberina Phase 1 BFD (`--no-ga`) places `97.45% ± 0.12%`
  in `0.61 ± 0.24` seconds, and Kuberina Phase 1 + GA places `99.28% ± 0.04%` (`6,167.50`
  of `6,212` GPUs) in `1,775.30 ± 83.25` seconds across the 8 uncontended seeds (`1,992.09 ±
  655.08` seconds across all 9), with zero inspector violations across all 20 blueprints.
  The record is `docs/references/sessions/2026-12-01-alibaba-overload-ceiling.md`.
- **Pre-deployment node consolidation frees 114.5 to 270.3 GPU servers against online FGD
  on the Alibaba GPU trace** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  X-14). Across seeds 42 to 45 at 60%, 70%, 80%, and 90% GPU demand (`16` snapshots with
  `arrival` omitted), Kuberina Phase 1 places 100% of Pods (`unplaced = 0`) with zero
  inspector violations in 30.65 to 59.90 seconds per snapshot, using 548.0, 665.8, 758.3,
  and 1,041.3 active nodes on average against 776.5, 902.8, 1,028.5, and 1,155.8 for FGD.
  Packing onto fewer servers raises partial-device stranded GPU by 6.5 to 77.3 GPUs at 60%
  to 80% load and lowers it by 26.0 GPUs at 90% load. The record is
  `docs/references/sessions/2026-11-29-alibaba-node-consolidation.md`.
- **A Go sequence tool reproduces the Alibaba simulator's tuned Pod sets without running
  simulator scheduling cells** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  X-11). `alibaba-tune-sequence` (`forge/cmd/alibaba-tune-sequence`) matches all 43,335
  logged arrivals of seeds 42 to 45 Pod-for-Pod in 0.05 seconds per seed, and
  `bench/alibaba/adapter.py` accepts `--seed` directly.
- **A first tutorial, [Plan your first cluster](docs/tutorials/plan-your-first-cluster.md).**
  It takes a reader with no Kuberina experience from the sample manifests in
  `forge/testdata/manifests` to a blueprint and pinned manifests, without a running
  cluster. Every command was run at commit `c15a04c`, and each step shows the output the
  reader should see. Writing it surfaced two defects, now tracked as K-2 (topology
  spread ignores the standard Kubernetes zone key) and K-3 (the MSC Irina testdata and
  the inspector predate IR v1) in `BACKLOG.md`. The tutorial and the README state both
  limits where a reader meets them.
- **A documentation style guide for this repository,** in `AGENTS.md` under *Writing
  documentation*. It adapts the Kubernetes documentation style guide and page content
  types to GitHub-rendered Markdown, and `CLAUDE.md` loads it for Claude Code.

### Changed
- **`docs/references/PAPER.md` updated to match the repository proof of work**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  [#26](https://github.com/AlexanderSlokov/kuberina/issues/26), P-1). The white paper now
  documents the three-component IR v1 pipeline (`kuberina-forge`, `kuberina-solver`,
  `inspector`), per-device fractional GPUs (`gpuDevices`, `gpuMilli`), stranded-GPU
  fragmentation, device-aware BFD, capacity-safe GA crossover and mutations, relative early
  stopping, the verified MSC Irina runs with affinity rules in force (`096177e` and
  `7da3068`, replacing the unsupported claim of zero violations on unread `pods:` entries),
  and the two Alibaba `cluster-trace-gpu-v2023` evaluations (`X-14` and `X-15`).
- **Free admission plans snapshots without reading `arrival`, packs GPU Pods before
  CPU-only Pods, and keeps crossover within capacity**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-12, X-13). On
  `gpuDevices` clusters, Phase 1 now consolidates feasible snapshots onto high-capacity
  nodes (`device_bfd`) and packs overload snapshots GPU-first without reading `arrival`,
  so manifests from `kuberina-forge in` plan identically to benchmark workloads. The
  trade move can now evict zero-GPU Pods that block CPU on GPU nodes, unplaced weights
  value `0.001` GPU above Pod count (`32,000 × per_pod`), and `crossover_within_capacity`
  eliminates capacity breaches across 300 trials on a nearly full cluster. MSC Irina FFD
  seed fitness is unchanged to the digit.

- **Under arrival order, the genetic algorithm does not beat the in-order walk on the
  Alibaba trace** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-7). On
  the seed-42 instance at `a0028f0`, a solve from scratch with the GA places a prefix of
  7,537 Pods in full and fails one of 7,667, while the walk with repair places the first
  7,775. FFD alone stops at 7,245. One GA probe near the boundary took about 1,775 seconds
  on 4 vCPU, against 16.71 seconds for the walk. The plan then dropped arrival order,
  because Kuberina plans a whole snapshot in one run, and the Founder kept the GA: on the
  snapshot, it raised the seed-42 allocation from 94.42% to 96.24% (ADR-0003, amendment of
  2026-11-28). The record is
  `docs/references/sessions/2026-11-28-e1-cross-check-ga.md`.
- **Free admission from the walk places more of the cluster than in-order admission**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-10). On the Alibaba
  seed-42 instance at `d7521ee`, `--admission free` ended at fitness 103,577,300.4708,
  5.22% below the walk it started from, with 8,405 Pods and 96.24% of the GPUs, against
  94.42% for in-order admission. The inspector found no violation. Free admission sees
  every Pod before it chooses, so it is an offline result. The solve took 2,102 seconds on
  4 vCPU, and the GA did not converge within its 1,000 generations. The record is
  `docs/references/sessions/2026-11-27-free-admission-from-walk.md`.
- **The walk can run without its repair** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  X-9). With `--admission in-order --no-repair`, the solver places each Pod by best fit
  and moves no Pod it admitted earlier, the rule an online scheduler such as FGD follows.
  On the Alibaba seed-42 instance at `7da3068`, it first rejects a Pod at arrival index
  7,653 and places 92.30% of the GPUs, against 7,775 and 94.34% with the repair, and the
  inspector found no violation. With `--admission free`, the solver now starts from the
  walk when every Pod has `arrival` (X-10). The record is
  `docs/references/sessions/2026-11-08-ga-moves-within-capacity.md`.
- **One solve of the Alibaba seed-42 instance has a measured cost, and the solver prints
  how long each phase takes** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  X-5). On 1,213 nodes and 10,866 Pods at `e5f520f`, an in-order walk without the GA took
  14.62 seconds and 40 MB, a solve with the GA 196.42 seconds and 450 MB, and a
  free-admission solve 1,313.81 seconds and 440 MB, and the inspector found no violation in
  any of them. The GA changed neither the admitted set nor the GPU allocation of 94.34%.
  Free admission ended at 93.05%, behind the walk, so read its results with that gap in
  mind. The record is `docs/references/sessions/2026-11-03-alibaba-scale-check.md`.
- **The objective weights for the Alibaba trace are fixed, and fragmentation counts
  stranded GPU room** ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24),
  S-2). Free room on a partly used GPU device, such as 400 milli-GPU beside a 600
  milli-GPU Pod, serves only small Pods. The fragmentation term now charges it, and
  in-order admission places each Pod on the node where it strands the least. The
  unplaced-Pod charge keeps its formula, and on the seed-42 instance it is 2,328 per
  Pod and 46,560 per GPU. Free admission gains a move that declines one GPU Pod and
  places several smaller Pods on its node; on the 134% fixture it raised the placed
  Pods from 3 to 9, at 96.88% of the GPUs instead of 100%, because the objective values
  one Pod at the smallest GPU request. The new `--no-ga` flag stops the solver after its
  first placement, which experiment E1 uses ([ADR-0003](docs/explanation/adr/0003-ga-must-beat-the-walk.md)).
  Clusters without GPU devices plan as before: the MSC Irina seed fitness is unchanged
  to the digit. The record is `docs/references/sessions/2026-11-03-objective-weights.md`.
- **The solver can leave Pods unplaced when demand exceeds capacity**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-4). With
  `--admission in-order`, the solver decides Pod by Pod in the order of the new
  `arrival` field: a Pod is admitted when it fits beside the Pods admitted before it,
  after moving at most one of them, and a rejected Pod stays rejected while later Pods
  are still tried. With `--admission free`, the solver may choose any set of Pods. Both
  write a blueprint that is `feasible: true` when no capacity is breached, with an
  `unplaced:` list and `metadata.admission`, and print the GPU allocation. On a fixture
  that asks for 134% of its GPUs, in-order admission placed 96.88% of the GPUs and free
  admission 100%, and the inspector, which checks the in-order rule with its own code,
  agreed. `kuberina-forge out` refuses a blueprint with unplaced Pods, because a
  partial plan serves benchmarks and is not applied to a cluster. Runs without
  `--admission` plan exactly as before: the MSC Irina seed fitness is unchanged to the
  digit. The fields are
  specified in `docs/references/ir-v1.md` §3.5 and §4.1, and the record is
  `docs/references/sessions/2026-11-01-admission.md`.
- **GPUs can be checked device by device**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-3). A node may
  declare `gpuDevices`, and a declaration may state `gpuMilli`, the share of each device
  it needs. On such a node, the solver and the inspector check that every Pod fits on
  real devices, in addition to the per-node GPU sum. Before this change, a half-GPU Pod
  was accepted onto a node whose eight GPUs were each 60% used, because 3.2 GPUs were
  free in total. The solver now reports that placement as 0.50 GPU over capacity, and
  the inspector reports a GPU device violation. Files without the two fields plan
  exactly as before: the MSC Irina seed fitness is unchanged to the digit. The fields
  are specified in `docs/references/ir-v1.md` §2 and §3.4, and the Alibaba trace
  adapter now writes them. The record is
  `docs/references/sessions/2026-11-01-per-device-gpu.md`.
- **A trace adapter converts the Alibaba GPU trace into Kuberina IR**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-2). The
  `bench/alibaba/` package reads the trace CSV files and the FGD simulator's logs and
  writes `infra.yaml`, `workloads.yaml`, and `sequence.csv`. The workload holds the
  Pods in the order the simulator offered them, and `sequence.csv` records which node
  each simulator policy chose for each Pod. For seed 42, the adapter writes 1,213 nodes
  and 10,866 Pods whose GPU demand, 8,075,080 milli-GPU, equals the simulator's logged
  arrivals at every Pod. The adapter writes nothing when the logs disagree with each
  other or with the trace. Run `make bench-alibaba-fetch` and then
  `make bench-alibaba-ir`. The record is
  `docs/references/sessions/2026-11-01-alibaba-trace-adapter.md`. The output is not yet
  a meaningful planning input: GPU stays one number per node until X-3, and every Pod
  must be placed until X-4.
- **The FGD scheduler simulator reproduces its published results on this workstation**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-1). On the Alibaba
  `openb_pod_list_default` trace with seed 42, FGD reaches 95.29% GPU allocation at
  130% arrived demand and Best-Fit reaches 93.13%, both identical to the published
  figures. The comparison of Kuberina against these schedulers rests on this check. The
  record is `docs/references/sessions/2026-10-31-fgd-simulator-calibration.md`.
- **The genetic algorithm's moves keep every node within capacity**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), X-8). Place, move, and
  swap now pick only nodes where the Pod fits. On the Alibaba seed-42 instance, they had
  breached capacity in 179 to 300 of 300 trials, and they breach in none at `7da3068`.
  On MSC Irina full packing, the GA now ends with 527 active nodes and 566 affinity
  violations, against 540 and 964 at `096177e`; it ran its full 1,000 generations in
  2,727 seconds, against 865 seconds. On seed 42 in order, it places 6 more Pods, for
  94.42% of the GPUs. Results of earlier GA runs are not comparable with new ones. The
  record is `docs/references/sessions/2026-11-08-ga-moves-within-capacity.md`.

### Fixed
- **Free admission no longer trades a capacity breach for placed Pods**
  ([#24](https://github.com/AlexanderSlokov/kuberina/issues/24), found by X-5). On the
  Alibaba seed-42 instance, free admission wrote an infeasible blueprint at 107.04% GPU
  allocation: a breach paid its 1,000,000 base penalty once, while each placed GPU
  saved 46,560 in unplaced charges. A breach now also pays the charge for leaving every
  Pod unplaced, so any feasible blueprint scores better. Runs without `--admission`
  score as before: the MSC Irina seed fitness is unchanged to the digit.
- **The banner of an infeasible blueprint is aligned.** Its second line, "# Written for
  inspection only", carried 13 spaces of source indentation into the file. The writer
  now lives in `solver/src/blueprint_yaml.rs`, with tests for the banner and for the
  document shape.
- **Affinity and anti-affinity rules now affect plans.**
  ([#26](https://github.com/AlexanderSlokov/kuberina/issues/26)) Before this change, no
  rule reached the solver: the fitness function looked targets up by bare Pod name, so
  `ai/trainer` as written by `kuberina-forge` matched nothing, and the MSC Irina testdata
  kept all its rules in a `pods:` list that the solver did not read. Targets now name a
  declaration (`ai/trainer`, every replica) or one Pod (`ai/trainer-0003`), and a target
  that names nothing is a parse error. Affinity follows Kubernetes semantics: one named
  Pod on the node satisfies the rule. The inspector reads IR v1 workloads and checks
  affinity with its own code, and the MSC Irina testdata is regenerated with
  declaration-level rules. `make solver-irina` and `make inspector-run` work again. With the rules in force, a plan of MSC Irina takes 865
  seconds instead of 185, uses the same 540 nodes, and leaves 964 rules unmet. Operators
  whose workloads name targets without a namespace must add it; the error message names
  the target. See `docs/references/sessions/2026-11-01-irina-with-affinity.md`.
- **`make test` runs every test suite.** It covers `kuberina-forge`, the solver, the
  inspector, and the benchmark scripts, which had no tests before.
- **The README describes what Kuberina does today, and its commands run.**
  ([#6](https://github.com/AlexanderSlokov/kuberina/issues/6),
  [#14](https://github.com/AlexanderSlokov/kuberina/issues/14))
  The `kuberina-forge in` example placed its flags after the source paths. The Go flag
  parser stops at the first source, so the command exited with "nothing to do" and wrote
  no IR. The example now puts flags first, and the README says why. The feature list no
  longer claims that Kuberina injects `nodeSelector`, affinity, and toleration rules into
  manifests: `kuberina-forge out` adds one required `nodeAffinity` per workload, and that
  is what the README now states. A *Before you begin* section lists the tools each
  `make` target needs, including `uv` for the inspector, benchmark, and research targets,
  which the README had not mentioned. A *What Kuberina is not* section states that
  Kuberina does not replace `kube-scheduler`, connect to a cluster, scale workloads, or
  re-plan by itself. The README follows the Kubernetes documentation style guide:
  second person, present tense, sentence-case headings, and no unmeasured performance
  claims. The one runtime figure it quotes, 185 seconds for MSC Irina, cites its session
  record. The licensing text is unchanged.

## [0.3.0] - 2026-11-01

### Added
- **`kuberina-forge`, the Go frontend and linker, is real.** The repository root no
  longer holds a seven-line stub; `forge/` holds a working CLI with two commands.
  `kuberina-forge in` reads Kubernetes manifests — files, directories, or stdin — and
  emits Kuberina IR: Nodes and DaemonSets become the infrastructure document,
  Deployments, StatefulSets, ReplicaSets, Jobs and bare Pods become workload
  declarations. Container requests are summed the way the kubelet sums them, Kubernetes
  quantities are converted to IR units (`2Ti` → 2048 GiB, `16000m` → 16 cores),
  `nvidia.com/gpu` and friends map onto the GPU dimension, and `podAffinity`
  `matchLabels` selectors are resolved into the `namespace/name` identities the solver
  works in. A selector it cannot express — `matchExpressions` — is reported rather than
  dropped. Reading stdin is what puts Helm and Kustomize in reach without linking
  either: `helm template ./chart | kuberina-forge in -`.
  `kuberina-forge out` links a blueprint back onto the manifests it was planned from,
  writing them out unchanged except for a required `nodeAffinity` restricting each
  workload to the nodes its replicas were planned onto. It refuses a blueprint the
  solver marked infeasible, one whose entries do not match the given manifests, and one
  whose own metadata disagrees with its body. Your manifests survive intact — images,
  env, probes, and any field Kuberina does not model are preserved, because the linker
  edits the document tree rather than re-serializing a lossy view of it. (#7)
- **Kuberina IR v1 is declared, with a normative specification.**
  `docs/references/ir-v1.md` states every field of every document kind, its type, unit,
  default, and whether it is required; where an implementation disagrees with it, the
  implementation has the bug. Documents now identify themselves with
  `apiVersion: kuberina.io/v1` and a `kind` — optional on input for older files, always
  written on output — and an `apiVersion` the binary does not implement is a parse
  error rather than a guess. `deny_unknown_fields` extends from the resource block to
  every IR structure, so a typo or a stale field name fails at parse time with the
  offending key named. Blueprints gain the same header plus a `metadata` block
  recording feasibility, pod count and active nodes, which is what lets the forge check
  a plan before acting on it. The stability contract — additive-only evolution inside
  v1, breaking changes to v2 — is [ADR-0002](docs/explanation/adr/0002-kuberina-ir-v1-stability-contract.md).
- **Explicit pod groups in the IR.** A `groups:` block declares a gang directly,
  carrying `name`, `members`, `min_members`, `colocate` and `nodeSelector`. Members name
  declarations as `namespace/name` and every replica joins. `min_members` and
  `colocate` were branched on by the CSP layer and the fitness function but no input
  file could set either, so partial gang admission and forced co-location were
  unreachable outside unit tests. The inline `gang:` shorthand keeps working with its
  existing defaults, an explicit declaration wins over it, and a pod claimed by two
  groups is an error. (#9)
- **Optional `observed` usage block in the IR.** A per-pod record of steady-state
  consumption — `window`, `p50`/`p95`/`p99`/`peak` in the same eight-dimensional shape
  as `requests`, and `exceeded_request_fraction` — parsed and carried but not yet packed
  against. Absent, behavior is byte-identical to before. It exists so any producer of
  telemetry can record usage on the same terms as every other input: a file the
  operator reviews, not an endpoint the planner polls. (#13)
- **Architecture decision records**, under `docs/explanation/adr/`.
  [ADR-0001](docs/explanation/adr/0001-go-component-is-a-cli.md) settles a
  contradiction the repository had carried in writing: `preplan.md` described an
  in-cluster controller while ROADMAP Phase 3 forbids a planner that re-plans itself.
  The Go component is a CLI with no control loop, no cluster writes, and no
  self-triggered re-planning; the operator concern moves to the Kuberina Integration
  Platform, a separate closed-source repository that talks to this one through the IR
  like any other producer.
- **Explicit feasibility verdict and exit codes for the solver.** A plan that does not
  fit is no longer printed under the heading "Final Blueprint" with exit code 0. The
  solver now classifies its result against real capacity first and the reserve second,
  and exits `0` when feasible, `2` when the plan fits the hardware but breaches the
  requested `--headroom` reserve, and `1` when it does not fit at all. A rejected plan
  prints under "Rejected Assignment (NOT a blueprint)" with the overflow broken out per
  dimension, and the exported YAML carries a warning header. CI pipelines can now branch
  on the exit code instead of parsing output. (#17)
- **`--headroom` and path overrides in `bench/mathematical_proof.py`.** The script had
  no command line at all; the three input paths were hardcoded. It now accepts
  `--headroom`, `--infra`, `--workloads` and `--solution`, and reports the LP lower
  bounds under both the real and the reserved capacity model with the approximation
  ratio for each, naming which one matches the run being verified. `make
  bench-proof-headroom-20` runs the reserved configuration. (#8)
- **Session records under `docs/references/sessions/`.** Benchmark runs, before/after
  comparisons and defect reproductions are now written down with the commit they were
  measured at and the command that produced them, before the session ends. `PAPER.md` is
  written from these records rather than from memory. The practice is documented in
  `AGENTS.md`; raw console output lives in `docs/plans/benchmarks/` and is cited by
  filename.
- **`BACKLOG.md`**, holding the concrete tasks that roadmap items decompose into. The
  documentation flow — `ROADMAP.md` for intent, `BACKLOG.md` for tasks, `CHANGELOG.md`
  for what shipped — is recorded in `AGENTS.md`.

### Changed
- **Component naming disambiguation.** Three distinct artifacts were all named
  `kuberina`, so which one a bare `kuberina plan` invoked depended on `PATH`
  ordering. The Rust binary is now `kuberina-solver` (`solver/Cargo.toml`) and the
  Python reference implementation's console script is now `kuberina-poc`
  (`research/pyproject.toml`). The importable Python module remains `kuberina`, so
  `python -m kuberina` and all existing imports are unaffected. The bare name
  `kuberina` is reserved for `kuberina-forge`, the user-facing CLI planned in v0.3.0.
- **Repository restructured into four named components.** `research/` was carrying
  three unrelated responsibilities under a name that implied disposable scratch work.
  It now holds only the Python reference implementation.
  - `inspector/` — the independent constraint validator and heatmap dashboard,
    promoted to a first-class component. It is cited in PAPER.md §6.5 as the external
    validator behind every published result.
  - `bench/` — MSC Irina testdata generation and the formal feasibility, quality, and
    significance proofs.
- **Makefile targets realigned to component prefixes:** `solver-*`, `inspector-*`,
  `bench-*`, `research-*`. `research-inspect` is now `inspector-run`, and
  `research-full-pipeline` is now `full-pipeline`. `research-generate-testdata`
  now writes into `research/testdata/` for the reference implementation; the target
  that writes into `solver/testdata/` is now `bench-generate-testdata`.

- **BREAKING: `--pareto 80` is now `--headroom 20`.** The old flag named the cap and the
  new one names the reserve, so the number inverts: `--pareto 80` and `--headroom 20`
  request the same thing. Operators think in terms of how much they are holding back,
  not what fraction they are allowed to fill, and the old name promised a Pareto
  frontier the flag never computed. The value is now validated — a percentage in
  `[0, 100)` — where `--pareto 800` was previously accepted. The Makefile target
  `solver-irina-pareto-80` is now `solver-irina-headroom-20`.
- **FFD pod ordering is now scale-invariant.** `synthetic_volume` scored each dimension
  in its native units — cores against GiB against MB/s — so the weights were doing the
  work of unit conversion rather than expressing priority. Each dimension now contributes
  the share of the largest node's capacity that the pod consumes, and the default weights
  are uniform. Dimensions with unconstrained capacity contribute nothing. (#18)
- **GA mutation is parameterized by expected relocations per chromosome, not per-gene
  probability.** `GaConfig.mutation_rate` is replaced by `mutations_per_child` and
  `init_mutations`, from which the per-gene rate is derived. A per-gene rate that gives a
  local move on a 50-pod chromosome randomizes a 2,714-pod chromosome completely; the
  new knobs mean the same value behaves the same way at any cluster size. (#19)
- **`docs/references/PAPER.md` §6 and §7 rewritten against the current repository.** All
  published figures descended from a 186-node testbed that commit `f7520f0` replaced with
  620 nodes, and none of them reproduced. The sections now report the run at commit
  `1ab1ad7`: 539 of 620 nodes under full packing, 615 of 620 while holding a 20% reserve,
  zero violations across all eight dimensions in both, and approximation ratios of 1.53
  and 1.39 each measured against a bound computed under the capacity model that run
  planned in. §4.2, §4.3, §8.3 and §8.5 were corrected in the same pass, and the abstract
  and conclusion restated. Errata E-1 through E-7 retire with them. The testbed's binding
  dimension is disk write throughput, not CPU, and the paper now says so. (#15, #8, #11)

### Fixed
- **GA early stopping never fired, so every run cost its full generation budget.** The
  convergence check reset its stale counter on any improvement at all, including gains of
  0.0003 on a fitness of 1.58 million, so a run making arbitrarily small progress ran to
  the end no matter what. Both MSC Irina configurations spent all 1,000 generations,
  roughly fifteen minutes each. Progress is now measured against a relative threshold —
  `GaConfig.min_relative_improvement`, defaulting to 0.01% of current best fitness — and
  the counter resets only on cumulative gains that exceed it. Both configurations now
  converge at generation 200 in about three minutes, a 4.9× speedup, and the solver
  prints the generation it converged at so a wall-clock figure means something. The
  reserved-capacity run gives up nothing measurable for the saving; the full-packing run
  finishes on 540 active nodes instead of 539, because the GA's only real gain in 1,000
  generations was a single chance node evacuation at generation ≈581. The threshold value
  is derived from the benchmark rather than tuned, and the derivation, the proof that no
  patience setting below 581 behaves differently on this instance, and the supporting
  literature are recorded in `docs/references/papers/ga-termination-criteria.md`;
  before-and-after measurements are in
  `docs/references/sessions/2026-09-06-ga-early-stop-threshold.md`. (#20)
- `README.md` documented `make solver-inspect`, a target that never existed; the
  validator target is now correctly referenced as `make inspector-run`.
- `README.md` linked to `./DESIGN.md`; the file lives at `docs/DESIGN.md`.
- `docs/DESIGN.md` §1 still described the main engine as Go. The optimization engine
  has been Rust since v0.1.0; the section now states the actual three-language split
  and marks the Go forge as planned rather than present.
- `docs/references/PAPER.md` §6.1 and §6.5 referenced the testdata generator and
  verification scripts at their pre-move `research/` paths.
- **The solver was planning in four of its eight dimensions.** The benchmark generator
  emitted throughput flat (`disk_read`, `net_in`) while Kuberina IR v0.2.0 nests it under
  `disk` and `network`. `RawResources` did not deny unknown fields, so `serde` silently
  discarded all four keys: pod I/O demand parsed as zero and node I/O capacity fell
  through to the unconstrained `f64::MAX` default. Every result published before this was
  produced against CPU, RAM, GPU and storage only. The generator now emits the nested
  shape, the parser rejects unknown fields rather than dropping them, and both Python
  tools normalize either shape on load. Caught by `inspector/`, which shares no code with
  the solver. (#16)
- **The genetic algorithm never searched.** `init_population` perturbed at rate 0.2 and
  `mutate` at 0.03, both per-gene, on a 2,714-gene chromosome — roughly 543 random
  relocations per initial individual and 81 per child. No offspring landed anywhere near
  its parent, elitism preserved the FFD seed unchanged, and every run terminated on the
  early-stopping criterion with its final fitness identical to the seed. The published
  conclusion that "FFD alone found the optimal seed" was an artifact of this. On the
  headroom configuration the fix improves final fitness 66× and removes 99.2% of the
  capacity overflow. (#19)
- **15 pods were being placed on a node that could not hold them, silently.** The FFD
  ordering defect above pushed I/O-heavy pods to the end of the queue, where they reached
  a fallback in `ffd_warmstart` that assigns a pod to a node without capacity and without
  recording that it did so. All 15 landed on the same node. With the ordering fixed the
  fallback is not reached on this benchmark. (#18)
- `solver/testdata/irina_infra.yaml` carried a generated header reading "100 Standard + 30
  Memory + 20 GPU nodes" while the generator emitted 400/120/100. The header is now
  computed from the data it describes.

## [0.2.0] - 2026-08-02

### Added
- **8-Dimensional MDBP Matrix:** Expanded the multi-dimensional bin packing model from 3 dimensions (CPU, RAM, GPU) to 8 dimensions by introducing `storage`, `disk_read`, `disk_write`, `net_in`, and `net_out` fields. This provides granular control over disk and network throughput to mitigate noisy neighbor issues.
- **Kuberina IR v0.2.0 Format:** Introduced a new intermediate representation (IR) structure for Kubernetes topology and workloads. Features include automated namespace flattening, replica unrolling, and gang auto-grouping based on annotations.
- **Topology Spread Constraints:** Added support for `TopologySpread` constraints (`maxSkew` and `topologyKey`) modeled as a soft penalty in the fitness function, promoting even distribution of replicas across zones and racks.
- **Kubernetes Quantity Parser:** Implemented a new context-aware parsing module (`quantity.rs`) to accurately convert standard Kubernetes resource notations (e.g., `512Mi`, `300m`, `10G`) into `f64` representations used by the solver.
- **Rack Topology Domain:** Added `rack` attribute to `Node` models to support hierarchical topology spread calculations.

### Changed
- **Fitness Function Overhaul:** Re-weighted FFD synthetic volume and GA fitness scalarization to accommodate the 8-dimensional space. Default unconstrained node dimensions (e.g., omitted I/O capacities) now gracefully default to `f64::MAX` to prevent artificial fragmentation penalties.
- **DaemonSet Deduction Phase:** Pre-deduction of DaemonSet overhead now properly propagates all 8 dimensions and new topology fields to the effective node capacity.

## [0.1.0] - Initial Release

### Added
- Initial Rust implementation of the genetic algorithm solver engine for Kubernetes pod scheduling.
- **Soft Gradient Penalties:** Introduced a differentiable penalty model for Hard Constraints (Capacity, NodeSelector) replacing previous `math.inf` implementations. This resolved the "Infeasible Plateau Anomaly" during large-scale `MSC Irina` stress tests, allowing the GA to navigate away from invalid states effectively.
- FFD (First Fit Decreasing) Warm-start for generating high-quality initial seeds.
- Basic 3-dimensional ResourceVector models (CPU, RAM, GPU).
