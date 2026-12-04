# Kuberina

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21582492.svg)](https://doi.org/10.5281/zenodo.21582492)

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
  node free.
- **Shared GPUs.** A node can declare its GPU devices with `gpuDevices`. A workload can
  declare the share of each device that it needs with `gpuMilli`. Kuberina then checks
  that each Pod fits on real devices. It also checks the GPU total of the node. For
  example, a Pod that needs half of a GPU does not fit on a node with eight GPUs that are
  each 60% used.
- **Admission for benchmarks.** With `--admission in-order` or `--admission free`, the
  solver can leave Pods unplaced when they ask for more than the cluster can hold. It
  lists these Pods under `unplaced:` in the blueprint. This mode is for comparisons with
  scheduler traces. The `kuberina-forge out` command does not accept a partial plan.
  The `--no-ga` flag stops the solver after its first placement, and the genetic
  algorithm does not run. The `--no-repair` flag makes the in-order walk place each Pod
  by best fit only, and it moves no Pod that it admitted before. An online scheduler
  uses the same rule.
- **A blueprint that your team can examine.** A _blueprint_ is the YAML file that gives
  the node of each Pod.
- **Manifest output.** The `kuberina-forge out` command writes your manifests again with
  a required `nodeAffinity`. This `nodeAffinity` keeps each workload on its planned
  nodes.
- **Independent validation.** The inspector checks the capacity, the GPU devices, the
  node selectors, the affinity rules, and the admission rules of a blueprint. It uses its
  own code. It also shows a heatmap of node utilization.

## How Kuberina works

Kuberina runs in three steps. Each step reads files and writes files. No step connects to
your cluster.

1. The `kuberina-forge in` command converts Kubernetes manifests and node definitions
   into _Kuberina IR_ (intermediate representation). Kuberina IR is two YAML files: one
   for the nodes and one for the workloads. [Kuberina IR v1](docs/references/ir-v1.md)
   gives the format.
1. The `kuberina-solver plan` command calculates the placement in three phases:
    1. Phase 0 subtracts the DaemonSet overhead.
    1. Phase 1 makes a first placement with first-fit decreasing (FFD). FFD places the
       largest Pods first.
    1. Phase 2 improves that placement with a _genetic algorithm_ (GA). The GA keeps a
       population of candidate plans. It combines and changes the best plans. It repairs
       each plan that breaks a hard constraint.

   The solver writes the blueprint to `kuberina_solution.yaml` in the current directory.
1. The `kuberina-forge out` command applies the blueprint to your original manifests.

## Before you begin

Install the tools for the components that you use:

| Tool | Necessary for |
|---|---|
| Rust toolchain | `solver-*` targets |
| Go 1.26 or later | `forge-*` targets |
| [uv](https://docs.astral.sh/uv/) | `inspector-*`, `bench-*`, and `research-*` targets |

The `inspector-*` and `bench-*` targets install PyYAML when they run, through
`uv run --with pyyaml`. The `research-*` targets use the locked environment in
`research/pyproject.toml`. The `full-pipeline` target needs Rust and uv.

Build the two binaries:

```shell
make forge-build     # needs Go; writes bin/kuberina-forge
make solver-build    # needs Rust; writes solver/target/debug/kuberina-solver
```

## Plan a deployment

1. Export your nodes. Convert them and your manifests into Kuberina IR:

    ```shell
    kubectl get nodes -o yaml > nodes.yaml
    kuberina-forge in --out-infra infra.yaml --out-workloads workloads.yaml \
        ./k8s nodes.yaml
    ```

    Put the flags before the sources. The `kuberina-forge` tool stops at the first source
    argument and does not read flags after it.

    If you render manifests with Helm or Kustomize, send the rendered output to
    `kuberina-forge in` through a pipe. Use `-` as the source:

    ```shell
    helm template ./chart | kuberina-forge in --out-workloads workloads.yaml -
    ```

1. Calculate a plan:

    ```shell
    kuberina-solver plan --infra infra.yaml --workloads workloads.yaml
    ```

    The output ends with lines similar to this:

    ```console
      (Full stowage plan exported to kuberina_solution.yaml)
      ✅ FEASIBLE — every hard constraint holds.
    ```

    The solver gives one of three verdicts:

    - FEASIBLE: the plan obeys all hard constraints.
    - RESERVE NOT MET: the plan fits, but it uses some of the capacity that `--headroom`
      keeps free.
    - INFEASIBLE — DO NOT APPLY: the cluster cannot hold the workloads as declared. The
      lines after the verdict list each resource that overflows.

1. Examine `kuberina_solution.yaml` with your team. To change the plan, edit `infra.yaml`
   or `workloads.yaml`. Then run the solver again.

1. Apply the approved blueprint to your manifests. Then deploy the result:

    ```shell
    kuberina-forge out --blueprint kuberina_solution.yaml --out ./planned ./k8s
    kubectl apply -f ./planned
    ```

    The output manifests are the same as your input manifests, with one addition: a
    required `nodeAffinity` on each workload. The `kuberina-forge out` command does not
    accept a blueprint that the solver marked infeasible. It also does not accept a
    blueprint that leaves Pods unplaced.

## Run the benchmark

The repository includes *MSC Irina*, a generated cluster of 620 nodes and 2,714 Pods.

To plan the benchmark and see the result, run these commands:

```shell
make solver-irina     # needs Rust
make inspector-run    # needs uv
```

The `make inspector-run` command writes `kuberina_dashboard.html`. Open it in a browser
to see the utilization heatmap.

At commit `096177e`, one plan of this cluster took 865 seconds. It used 540 of the 620
nodes. It did not satisfy 964 of its soft affinity and anti-affinity rules. The session
record
[2026-11-01-irina-with-affinity](docs/references/sessions/2026-11-01-irina-with-affinity.md)
gives the commands and the full results.

## What Kuberina is not

Kuberina:

- Does not replace `kube-scheduler`. The cluster scheduler binds each Pod, in the limits
  of the `nodeAffinity` that Kuberina adds.
- Does not connect to a running cluster. It does not monitor or change a running cluster.
- Does not scale workloads.
- Does not plan again automatically when usage changes. To update a plan, run the solver
  again.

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
| `forge/` | `kuberina-forge` | Go | Converts manifests to Kuberina IR (`in`). Applies a blueprint to manifests as node affinity (`out`). Runs as a CLI. See [ADR-0001](docs/explanation/adr/0001-go-component-is-a-cli.md). |
| `solver/` | `kuberina-solver` | Rust | The optimization engine: FFD warm start, genetic algorithm, and constraint repair in an 8-dimensional model. |
| `inspector/` | Inspector | Python | Constraint validator and heatmap dashboard. It shares no code with the solver. Thus, its result is an independent check. |
| `bench/` | Benchmarks | Python | Generates the MSC Irina test data. Runs the feasibility, quality, and significance proofs. |
| `research/` | Reference implementation | Python | The first implementation of the three-phase pipeline. It validated the model before the Rust port. |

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
