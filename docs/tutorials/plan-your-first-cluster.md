# Plan your first cluster

This tutorial takes you from a set of Kubernetes manifests to a verified placement
blueprint and back to manifests that are ready to deploy. You work with a sample cluster
of three nodes and three Pods, so every step finishes in less than a second and you can
read every line of the output. No running cluster is needed.


## Objectives

- Build the `kuberina` CLI and the `kuberina-engine` optimization engine.
- Convert Kubernetes manifests into Kuberina IR v1.
- Calculate and automatically verify a placement blueprint.
- Write manifests that pin each workload to its planned node.


## Before you begin

You need these tools:

- Git.
- Go 1.26 or later, to build `kuberina`. See [Download and install Go](https://go.dev/doc/install).
- A Rust toolchain, to build `kuberina-engine`. See
  [Install Rust](https://www.rust-lang.org/tools/install).

You do not need `kubectl`, Python, or access to a cluster.


## Build the tools

1. Clone the repository and enter it:

    ```shell
    git clone https://github.com/AlexanderSlokov/kuberina.git
    cd kuberina
    ```

1. Build both binaries:

    ```shell
    make cli-build
    make engine-build
    ```

    The first command writes `bin/kuberina`. The second writes
    `engine/target/debug/kuberina-engine`.

1. Add both binaries to your `PATH` for this terminal session:

    ```shell
    export PATH="$PWD/bin:$PWD/engine/target/debug:$PATH"
    ```

1. Create a working directory with a copy of the sample manifests, and move into it:

    ```shell
    mkdir -p /tmp/kuberina-tutorial
    cp -r cli/testdata/manifests /tmp/kuberina-tutorial/k8s
    cd /tmp/kuberina-tutorial
    ```


## Look at the sample cluster

The `k8s` directory holds two files. The `cluster-nodes.yaml` file describes three
nodes, in the same format that `kubectl get nodes -o yaml` prints:

| Node | Zone | CPU | Memory | GPUs | Notes |
|---|---|---|---|---|---|
| `gpu-a` | az-1 | 64 | 256 GiB | 8 | Label `accelerator: h100`. Taint `dedicated=ml:NoSchedule`. |
| `gpu-b` | az-2 | 64 | 256 GiB | 8 | Label `accelerator: h100`. |
| `std-a` | az-1 | 16 | 64 GiB | 0 | |

A _taint_ marks a node so that only Pods with a matching _toleration_ can run on it. Here,
`gpu-a` accepts only Pods that tolerate the `dedicated` taint.

The `workloads.yaml` file describes the workloads:

- A Deployment named `trainer` with 2 replicas. Each replica asks for 1 GPU and selects
  nodes labeled `accelerator: h100`. It tolerates the `dedicated` taint.
- A Deployment named `parameter-server` with 1 replica. Its Pod affinity requires it to
  run on the same node as a `trainer` Pod. It does not tolerate the `dedicated` taint.
- A DaemonSet named `node-exporter`, which runs one Pod on every node.

Before you continue, predict where the three Pods should go. The trainers need an H100
node, so they can use `gpu-a` or `gpu-b`. The parameter server cannot use `gpu-a`,
because of the taint, and its affinity puts it next to a trainer.


## Convert the manifests into Kuberina IR

_Kuberina IR_ (intermediate representation) is the input format of the optimization
engine: one YAML file that describes the nodes and one that describes the workloads. The
`kuberina convert` command writes both.

1. Convert the manifests:

    ```shell
    kuberina convert --out-infra infra.yaml --out-workloads workloads.yaml ./k8s
    ```

    Put flags before the source directory. The CLI stops reading flags at the first
    source argument.

    The output is similar to this:

    ```console
    Kuberina converted manifests to IR v1:
      + infra.yaml  (3 nodes, 1 DaemonSets)
      + workloads.yaml  (2 workloads across 1 namespaces)
    ```

1. Open `workloads.yaml` and find the `trainer` entry:

    ```yaml
    - name: trainer
      replicas: 2
      requests:
        cpu: 8.25
        ram: 32.5
        gpu: 1
      nodeSelector:
        accelerator: h100
    ```

    The `trainer` Pod has two containers. The trainer container asks for 8 CPUs and
    32 GiB of memory, and the log shipper asks for 0.25 CPU and 0.5 GiB. The tool adds
    them up the same way the kubelet does, so the IR records one request of 8.25 CPUs and
    32.5 GiB per Pod. Memory is in GiB.


## Calculate and check a blueprint

1. Run `kuberina solve`:

    ```shell
    kuberina solve --infra infra.yaml --workloads workloads.yaml --out blueprint.yaml
    ```

    `kuberina solve` runs `kuberina-engine` to calculate the placement and then runs the
    independent Go verifier (`kuberina check`) automatically. The output ends with lines
    similar to this:

    ```console
    Kuberina calculated the following placement (1 DaemonSet subtracted from node capacity):

      - gpu-a  (empty)
      + gpu-b  (CPU 20.50/63.90 [32%], RAM 81.00/255.88 GiB [32%], GPU 2/8)
          + ai/parameter-server-0
          + ai/trainer-0000
          + ai/trainer-0001

      - std-a  (empty)

    Blueprint: 3 Pods placed, 1 of 3 nodes used, 2 empty.

    ─────────────────────────────────────────────────────────────────────────────

    Saved the blueprint to: blueprint.yaml

    To write manifests pinned to these nodes, run:
        kuberina render --blueprint "blueprint.yaml" --out <dir> <manifests>

    Kuberina checked the blueprint:
      + 3 Pods placed on 1 of 3 nodes.

    ─────────────────────────────────────────────────────────────────────────────

    Check passed: 0 hard constraint violations.
    ```

1. Read the node capacities. The `node-exporter` DaemonSet runs on every node and asks
   for 0.1 CPU and 0.125 GiB. The engine subtracts that overhead before placement, so
   `gpu-b` offers 63.90 CPUs and 255.88 GiB of memory instead of 64 CPUs and 256 GiB.

1. Read the placement. All three Pods are on `gpu-b`, while `gpu-a` and `std-a` stay
   empty. This matches the prediction:

    - The trainers need an H100 node: `gpu-a` or `gpu-b`.
    - The parameter server cannot use `gpu-a`, and its affinity puts it next to a
      trainer.
    - The engine prefers plans that use fewer nodes, and one node holds all three Pods
      at 32% CPU.

1. Read the check result. `Check passed: 0 hard constraint violations.` confirms that the
   independent Go verifier checked every hard constraint from scratch without sharing code
   with `kuberina-engine`.

> [!CAUTION]
> The `trainer` Deployment also asks Kubernetes to spread its replicas across zones,
> with at most one replica of difference between zones. This plan puts both replicas in
> zone az-2, and the engine reports no penalty for it. Currently, `kuberina-engine`
> ignores topology spread rules that use the standard Kubernetes key
> `topology.kubernetes.io/zone`. The fix is tracked as K-2 in
> [BACKLOG.md](../../BACKLOG.md).


## Read the blueprint and create a heatmap

1. Print `blueprint.yaml`:

    ```shell
    cat blueprint.yaml
    ```

    The output is similar to this:

    ```yaml
    apiVersion: kuberina.io/v1
    kind: Blueprint
    metadata:
      feasible: true
      pods: 3
      activeNodes: 1
    solution:
      ai/parameter-server-0: gpu-b
      ai/trainer-0000: gpu-b
      ai/trainer-0001: gpu-b
    ```

    Each line under `solution` maps one Pod to one node, and each Pod is named
    `<namespace>/<workload>-<index>`. A team examines this file before deployment. To
    change the plan, edit `infra.yaml` or `workloads.yaml` and run `kuberina solve` again.

1. Optional: run `kuberina check` with `--html` to write a node utilization heatmap:

    ```shell
    kuberina check --infra infra.yaml --workloads workloads.yaml \
        --blueprint blueprint.yaml --html dashboard.html
    ```


## Write the planned manifests

1. Render the original manifests with the approved blueprint:

    ```shell
    kuberina render --blueprint blueprint.yaml --out ./planned ./k8s
    ```

    The output is similar to this:

    ```console
    Kuberina added required nodeAffinity to the planned workloads:
      ~ ai/parameter-server  -> gpu-b (1 replica(s))
      ~ ai/trainer  -> gpu-b (2 replica(s))

    ─────────────────────────────────────────────────────────────────────────────

    Wrote 2 manifest file(s) to: ./planned

    No cluster was modified. To deploy, examine the files and run:
        kubectl apply -f "./planned"
    ```

1. Open `planned/workloads.yaml` and find the `trainer` Deployment. The tool added one
   block to its Pod template:

    ```yaml
    affinity:
      nodeAffinity:
        requiredDuringSchedulingIgnoredDuringExecution:
          nodeSelectorTerms:
            - matchExpressions:
                - key: kubernetes.io/hostname
                  operator: In
                  values:
                    - gpu-b
    ```

    This _node affinity_ tells `kube-scheduler` that the Pods can run only on the node
    named `gpu-b`. Everything else in the file matches the original manifest.

On a real cluster, you would now run `kubectl apply -f ./planned`.


## Clean up

1. Leave the working directory and delete it:

    ```shell
    cd -
    rm -rf /tmp/kuberina-tutorial
    ```


## Next steps

- Plan your own cluster with the steps in [Plan a deployment](../../README.md#plan-a-deployment).
- Read the input and output formats in [Kuberina IR v1](../references/ir-v1.md).
- Learn why `kuberina` runs as a command-line tool in
  [ADR-0001](../explanation/adr/0001-go-component-is-a-cli.md).
- Read the mathematical model in [PAPER.md](../references/PAPER.md).
