<p align="left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/naughtian-kuberina-lockup-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/brand/naughtian-kuberina-lockup-light.svg" />
    <img alt="Naughtian Kuberina" src="docs/assets/brand/naughtian-kuberina-lockup-light.svg" height="58" />
  </picture>
</p>

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21582491.svg)](https://doi.org/10.5281/zenodo.21582491)

Kuberina is a command-line tool. It plans where Pods run in a heterogeneous Kubernetes
cluster before you deploy them. It reads your node inventory and your workload
manifests. It finds a placement that puts the Pods on as few nodes as possible and obeys
their constraints. It writes the result to a file that your team can examine.

To try it on a sample cluster of three nodes, follow
[Plan your first cluster](docs/tutorials/plan-your-first-cluster.md).

The method comes from maritime stowage planning: the problem of loading cargo onto a
container ship, for example the *MSC Irina*. Kuberina uses nodes as holds and Pods as
cargo. It solves placement as a multi-dimensional bin packing problem with constraints.

## Why you need Kuberina

The default Kubernetes scheduler, `kube-scheduler`, places each Pod when the Pod
arrives. It makes each decision in milliseconds. It does not know the Pods that arrive
after it. On a cluster with CPU, memory, and GPU nodes, these single decisions fragment
the capacity. The free resources are on many nodes, in quantities that are too small for
the next workload.

These decisions also make no record. For example, one node can run at 98% CPU and a
different node at 15%. No document tells how the cluster got to that state.

Kuberina plans the placement of all Pods together, before deployment. It writes the plan
to a file. You can read the plan, discuss it, change the input, and plan again. The
cluster does not change until you apply the plan.

## What Kuberina provides

- **Placement in eight resource dimensions.** Kuberina packs Pods against CPU, memory,
  GPU, storage, disk read and write throughput, and network ingress and egress.
- **Constraints.** A _hard constraint_ is a rule that a plan must obey. A _soft
  constraint_ is a preference that Kuberina gives a score. Node selectors and taints are
  hard constraints. Pod affinity, anti-affinity, and topology spread are soft
  constraints. A Pod group has a minimum number of members. Kuberina gives a penalty to a
  plan that places fewer members than that minimum.
- **DaemonSet overhead.** Before Kuberina plans, it subtracts the DaemonSet requests from
  the allocatable capacity of each node.
- **Capacity headroom.** The `--headroom` flag keeps a percentage of the capacity of each
  node free for cluster growth. It does **not** prevent out-of-memory (OOM) kills.
- **Memory packing modes.** By default, Kuberina packs memory by `requests.ram`
  (`--pack-memory-by request`). You can also pass `--pack-memory-by` to `kuberina solve`
  (and `kuberina check`) with `usage-p99`, `usage-peak`, or `limit`:
  - `request` (default): packs each Pod at `requests.ram`.
  - `usage-p99` / `usage-peak`: packs each Pod at `max(requests.ram, usage.p99.ram)` or
    `max(requests.ram, usage.peak.ram)`.
  - `limit`: packs each Pod at `max(requests.ram, limits.ram)`, or warns and falls back
    to `requests.ram` when `limits.ram` is absent.

  `kuberina solve` records non-default modes in `metadata.packMemoryBy` in
  `blueprint.yaml`, and `kuberina check` uses that value automatically unless you pass
  `--pack-memory-by`. When any workload declares `limits.ram`, `blueprint.yaml` also
  reports per-node `memoryLimits` (`limits`, `allocatable`, and `overcommitted`), and both
  `kuberina solve` and `kuberina check` warn when an active node has `limits` above
  `allocatable`.
- **Shared GPUs.** A node can declare its GPU devices with `gpuDevices`. A workload can
  declare the share of each device that it needs with `gpuMilli`. Kuberina then checks
  that each Pod fits on real devices. It also checks the GPU total of the node. For
  example, a Pod that needs half of a GPU does not fit on a node with eight GPUs that are
  each 60% used.
- **Admission for benchmarks.** With `--admission in-order` or `--admission free`,
  `kuberina solve` (and `kuberina-engine`) can leave Pods unplaced when demand exceeds
  cluster capacity. It lists these Pods under `unplaced:` in `blueprint.yaml`. This mode
  is for comparisons with scheduler traces. The `kuberina render` command does not accept
  a partial blueprint. The `--no-ga` flag stops the engine after its first placement, and
  the genetic algorithm does not run. The `--no-repair` flag makes the in-order walk
  place each Pod by best fit only, and it moves no Pod that it admitted before.
- **A blueprint that your team can examine.** A _blueprint_ is the YAML file
  (`blueprint.yaml`) that gives the node of each Pod.
- **Independent verification and heatmap reports.** `kuberina check` checks capacity,
  GPU devices, node selectors, affinity rules, and admission rules with Go code that
  shares no code with the Rust engine. `kuberina solve` runs this check automatically.
  Pass `--html <file>` to write an interactive utilization heatmap.
- **Manifest output.** The `kuberina render` command writes your manifests again with a
  required `nodeAffinity`. This `nodeAffinity` keeps each workload on its planned nodes.

## How Kuberina works

Kuberina runs in three steps through one user-facing CLI (`kuberina`). Each step reads
files and writes files. No step connects to your cluster.

1. `kuberina convert` converts Kubernetes manifests and node definitions into
   _Kuberina IR_ (intermediate representation). Kuberina IR is two YAML files: one for
   the nodes and one for the workloads. [Kuberina IR v1](docs/references/ir-v1.md) gives
   the format.
1. `kuberina solve` invokes `kuberina-engine` to calculate the placement in three phases:
    1. Phase 0 subtracts the DaemonSet overhead.
    1. Phase 1 makes a first placement with first-fit decreasing (FFD) or device-aware
       best-fit decreasing (BFD).
    1. Phase 2 improves that placement with a _genetic algorithm_ (GA). The GA keeps a
       population of candidate plans. It combines and changes the best plans. It repairs
       each plan that breaks a hard constraint.

   The engine writes the blueprint to `blueprint.yaml` (or the `--out` path), and
   `kuberina solve` immediately runs the independent Go verifier (`kuberina check`) on
   the output before exiting.
1. `kuberina render` applies the approved blueprint to your original manifests.

## Before you begin

Install the tools for the components that you use:

| Tool | Necessary for |
|---|---|
| Go 1.26 or later | `cli-*` targets (`kuberina`) |
| Rust toolchain | `engine-*` targets (`kuberina-engine`) |
| [uv](https://docs.astral.sh/uv/) | `bench-*`, `paper-*`, and `research-*` targets only |

Operators who convert, solve, check, and render manifests need only Go and Rust. Python
and `uv` are only for benchmark and research scripts.

Build the two binaries:

```shell
make cli-build       # needs Go; writes bin/kuberina
make engine-build    # needs Rust; writes engine/target/debug/kuberina-engine
```

## Plan a deployment

1. Export your nodes. Convert them and your manifests into Kuberina IR:

    ```shell
    kubectl get nodes -o yaml > nodes.yaml
    kuberina convert --out-infra infra.yaml --out-workloads workloads.yaml \
        ./k8s nodes.yaml
    ```

    Put the flags before the sources. The `kuberina` CLI stops reading flags at the first
    source argument.

    If you render manifests with Helm or Kustomize, send the rendered output to
    `kuberina convert` through a pipe. Use `-` as the source:

    ```shell
    helm template ./chart | kuberina convert --out-workloads workloads.yaml -
    ```

1. Calculate and verify a blueprint:

    ```shell
    kuberina solve --infra infra.yaml --workloads workloads.yaml --out blueprint.yaml
    ```

    `kuberina solve` locates `kuberina-engine` from `--engine`, `KUBERINA_ENGINE`, the
    directory of `kuberina`, or `PATH`, runs the optimizer, and checks the blueprint
    automatically. Both `kuberina` and `kuberina-engine` disable ANSI colors automatically
    when piped or when `--no-color` or `NO_COLOR` is set.

    The output ends with lines similar to this:

    ```console
    Blueprint: 3 Pods placed, 1 of 3 nodes used, 2 empty.

    ─────────────────────────────────────────────────────────────────────────────

    Saved the blueprint to: blueprint.yaml

    Kuberina checked the blueprint:
      + 3 Pods placed on 1 of 3 nodes.

    ─────────────────────────────────────────────────────────────────────────────

    Check passed: 0 hard constraint violations.
    ```

    The solver gives one of three exit codes:

    - `0` (feasible): the plan obeys all hard constraints and passes independent checks.
    - `2` (reserve not met): the plan fits real node capacity, but uses some capacity that
      `--headroom` keeps free.
    - `1` (infeasible or check failed): the cluster cannot hold the workloads as declared,
      or the independent check detected a hard violation.

1. Examine `blueprint.yaml` with your team. To generate an interactive node utilization
   heatmap at any time, run:

    ```shell
    kuberina check --infra infra.yaml --workloads workloads.yaml \
        --blueprint blueprint.yaml --html kuberina_dashboard.html
    ```

    To change the plan, edit `infra.yaml` or `workloads.yaml`, then run `kuberina solve`
    again.

1. Apply the approved blueprint to your manifests. Then deploy the result:

    ```shell
    kuberina render --blueprint blueprint.yaml --out ./planned ./k8s
    kubectl apply -f ./planned
    ```

    The output manifests are the same as your input manifests, with one addition: a
    required `nodeAffinity` on each workload. The `kuberina render` command does not
    accept a blueprint that the engine marked infeasible. It also does not accept a
    blueprint that leaves Pods unplaced.

## Run the benchmark

The repository includes *MSC Irina*, a generated cluster of 620 nodes and 2,714 Pods.

To plan the benchmark and verify the result with an HTML heatmap, run these commands:

```shell
make engine-irina      # needs Rust; writes engine/blueprint.yaml
make cli-check-irina   # needs Go; writes kuberina_dashboard.html
```

Open `kuberina_dashboard.html` in a browser to examine the utilization heatmap.

At commit `7da3068`, one full-packing plan of this cluster used 527 of the 620 nodes and
left 566 soft affinity rules unmet, with zero hard violations. The session records
[2026-11-08-ga-moves-within-capacity](docs/references/sessions/2026-11-08-ga-moves-within-capacity.md)
and [2026-12-29-go-verifier-parity](docs/references/sessions/2026-12-29-go-verifier-parity.md)
give the commands and full results.

## What Kuberina is not

Kuberina:

- Does not replace `kube-scheduler`. The cluster scheduler binds each Pod, in the limits
  of the `nodeAffinity` that Kuberina adds.
- Does not connect to a running cluster. It does not monitor or change a running cluster.
- Does not scale workloads.
- Does not plan again automatically when usage changes. To update a plan, run
  `kuberina solve` again.

## Documentation

| Document | Readers | Contents |
|---|---|---|
| [PAPER.md](docs/references/PAPER.md) | Researchers, reviewers | Mathematical foundation, problem formulation, and experimental results |
| [DESIGN.md](docs/DESIGN.md) | Contributors, maintainers | Architecture, data model, CLI design, and test strategy |
| [Kuberina IR v1](docs/references/ir-v1.md) | Tool authors, operators | Normative specification of the input and output documents |
| [Architecture decisions](docs/explanation/adr/README.md) | Contributors | Recorded design decisions and their reasons |
| [ROADMAP.md](ROADMAP.md) | All readers | Planned milestones |
| [CHANGELOG.md](CHANGELOG.md) | Operators | Changes in each release |

## Repository layout

| Path | Component | Language | Description |
|---|---|---|---|
| `cli/` | `kuberina` | Go | Single user-facing CLI: `convert`, `solve`, `check` (with optional HTML heatmap), and `render`. Shares zero optimization code with `engine/`. See [ADR-0001](docs/explanation/adr/0001-go-component-is-a-cli.md) and [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md). |
| `engine/` | `kuberina-engine` | Rust | Pure IR v1 optimization engine: Phase 0 DaemonSet subtraction, FFD/BFD warm start, genetic algorithm, and constraint repair in an 8-dimensional model. |
| `bench/` | Benchmarks | Python + Go | Generates the MSC Irina test data, converts Alibaba GPU traces (`alibaba-tune-sequence`), and runs feasibility, quality, and significance proofs. |
| `research/` | Reference implementation | Python | Historical pre-v1 prototype of the three-phase pipeline that validated the model before the Rust port. |

## Licensing roadmap

Kuberina employs a 3-phase licensing strategy to ensure sustainable development, protect intellectual property and deliver a fully permissive open-source project to the community. 

Please read the following licensing transitions carefully. By using, modifying, or distributing this software, you acknowledge and agree to this roadmap. 

> **Important Note for Contributors:** To ensure the project retains the legal ability to execute these planned license transitions, all community contributions (Pull Requests) require agreeing to our Contributor License Agreement (CLA). This grants the project author the right to re-license your contributions in accordance with the roadmap below.

### Phase 1: Kuberina (AGPLv3)

**Applies to:** All current versions starting from `0.1.0`, and all subsequent releases, up to (but not including) version `12.0.0`, unless Phase 2 is triggered first.  
**License:** **GNU Affero General Public License v3.0 (AGPLv3)**.  
**Implication:** Any modifications or deployments of Kuberina provided as a network service must make their source code available to users under the same AGPLv3 license.  

### Phase 2: Naughtian Kuberina (SSPLv1)

**Trigger Condition:** The formal legal incorporation of the author's corporate entity (e.g., "Naughtian Lab" or "Naughtian Corp").  
**Action:** Upon this event, the intellectual property and repository ownership of Kuberina will be transferred to said corporate entity.   
**License:** From the exact date of transfer forward, all new versions and commits of Kuberina will be licensed under the **Server Side Public License v1 (SSPLv1)**.  
*Note: Previously released AGPLv3 versions will permanently remain AGPLv3. Re-licensing applies strictly to new releases following the corporate transfer.*  

### Phase 3: Liberated Kuberina (Apache License 2.0)

The project is committed to an eventual transition to a fully permissive model. The repository and its subsequent releases will transition to the **Apache License 2.0** upon the occurrence of *either* of the following strategic milestones:

1. **CNCF Donation Initiative:** Prior to, and as a formal step for, donating Kuberina to the Cloud Native Computing Foundation (CNCF), the project will be re-licensed to Apache 2.0 to comply with CNCF's intellectual property policies.
2. **Reaching Version 12.0.0:** Kuberina officially reaches the `12.0.0` milestone.

*(To guarantee Kuberina's permanent availability to the open-source community regardless of versioning speed, any given release of Kuberina will automatically transition to the Apache License 2.0 exactly 48 months after its initial release date).*

**LTS Roadmap:** Upon the release of `12.0.0`, the project will establish a dedicated Long-Term Support branch (`12.0.0-lts`). It is the explicit intent and roadmap of the project's governing entity to provide a minimum **5-year window of maintenance and security patching** for this specific LTS release under the Apache 2.0 license.
