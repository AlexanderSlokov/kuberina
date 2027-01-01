# Kuberina IR v1 — specification

**Status:** normative. This document defines Kuberina IR v1. Where an implementation
and this document disagree, the implementation has a bug.
**Governing decision:** [ADR-0002](../explanation/adr/0002-kuberina-ir-v1-stability-contract.md).
**Implementations:** `engine/src/parser.rs` (Rust optimization engine reader),
`cli/` (`kuberina` Go CLI: `convert`, `check`, and `render`), and
`bench/gen_irina_testdata.py` (benchmark generator). The `research/` directory holds the
historical pre-v1 Python prototype and is not a normative IR v1 implementation.

IR v1 has three document kinds: **Infrastructure**, **Workloads**, and **Blueprint**.
The first two are inputs to `kuberina-engine`; the third is its output and the input to
`kuberina check` and `kuberina render`.

---

## 1. Rules that apply to every document

**Header.** Every document may carry `apiVersion: kuberina.io/v1` and a `kind`. Both
are optional on input, and their absence means v1. A present `apiVersion` naming a
version the reader does not implement is an **error**, as is a `kind` that does not
match the document being read. Every document Kuberina writes carries both.

**Unknown fields are errors.** Every mapping in this specification is closed. A key not
listed here fails the parse, and the error names the offending key. This is not
strictness for its own sake: a dropped key once left the solver planning in four of its
eight dimensions while reporting eight, and no test caught it.

**Additive evolution.** Within v1, new *optional* fields may appear; their absence
always reproduces the behavior described here. Meanings, units, defaults and
requiredness do not change inside v1 — that is what v2 is for.

**Units are normative.**

| Quantity | Unit | Notes |
|---|---|---|
| `cpu` | cores | `2500m` is accepted and means 2.5 |
| `ram`, `storage` | GiB | `512Mi` → 0.5, `2Gi` → 2.0 |
| `gpu` | whole devices | a fraction of one device is stated with `gpuMilli` (§3.4); a bare fractional `gpu` is accepted only where no node declares `gpuDevices` |
| `disk.read`, `disk.write` | MB/s | `5G` → 5000 |
| `network.in`, `network.out` | MB/s | same scale as disk |

Anywhere a number is accepted, a Kubernetes quantity string is accepted too, and both
parse through `engine/src/quantity.rs` (Rust) and `cli/internal/quantity/` (Go).

**The resource block.** Wherever `resources`, `requests`, `allocatable`, or a
`usage` percentile appears, it has this shape and no other:

```yaml
cpu: 4.0
ram: 16Gi
gpu: 1
storage: 100Gi
disk:
  read: 500
  write: 500
network:
  in: 1000
  out: 1000
```

Flat spellings such as `disk_read` or `net_in` are **not** part of IR v1 and are
rejected. Omitted dimensions default to `0` for demand (pods, DaemonSets, `usage`
percentiles) and to *unconstrained* for node `allocatable`, so a homelab file may omit
throughput entirely and mean "not a limit here".

---

## 2. Infrastructure document

The cluster the plan is made against.

```yaml
apiVersion: kuberina.io/v1
kind: Infrastructure

nodes:
  - name: gpu-008                  # required, unique
    zone: az-1                     # optional, default ""
    rack: r14                      # optional, default ""
    labels:                        # optional, default {}
      accelerator: h100
    taints:                        # optional, default []
      - key: dedicated
        value: ml
        effect: NoSchedule
    allocatable:                   # optional; omitted dimensions are unconstrained
      cpu: 64
      ram: 256Gi
      gpu: 8
      storage: 2Ti
      disk: { read: 2000, write: 2000 }
      network: { in: 10000, out: 10000 }
    gpuDevices: 8                  # optional, see §3.4

daemonsets:
  - name: node-exporter            # required
    resources:                     # optional, default all-zero
      cpu: 0.1
      ram: 128Mi
    nodeSelector: {}               # optional, default {}
    tolerations: []                # optional, list of taint keys
```

| Field | Type | Required | Default |
|---|---|---|---|
| `nodes[].name` | string | yes | — |
| `nodes[].zone`, `.rack` | string | no | `""` |
| `nodes[].labels` | map[string]string | no | `{}` |
| `nodes[].taints[].key` | string | yes within a taint | — |
| `nodes[].taints[].value`, `.effect` | string | no | `""` |
| `nodes[].allocatable` | resource block | no | unconstrained per dimension |
| `nodes[].gpuDevices` | integer ≥ 1 | no | absent: GPU is checked as one sum per node |
| `daemonsets[].name` | string | yes | — |
| `daemonsets[].resources` | resource block | no | zero |
| `daemonsets[].nodeSelector` | map[string]string | no | `{}` |
| `daemonsets[].tolerations` | list[string] | no | `[]` |

**Semantics.** DaemonSet resources are subtracted from every node's allocatable capacity
before planning begins (Phase 0). Taints and tolerations are
matched on `key` only; `value` and `effect` are accepted, preserved in the file, and
not yet interpreted.

**GPU devices.** A node with `gpuDevices: n` has `n` GPU devices of 1,000 milli-GPU
each, and the Pods placed on it must fit device by device (§3.4). Its `allocatable.gpu`
may be omitted, which sets it to `n`. A different value is an error that names the node
and both values. DaemonSet GPU requests reduce `allocatable.gpu` only and occupy no
device.

---

## 3. Workloads document

What is to be placed.

```yaml
apiVersion: kuberina.io/v1
kind: Workloads

namespaces:
  ai:
    - name: trainer                # required, unique within its namespace
      replicas: 4                  # optional, default 1
      requests:                    # optional, default all-zero
        cpu: 8
        gpu: 1
        ram: 64Gi
      limits:                      # optional, closed mapping (ram only)
        ram: 64Gi                  # optional, GiB; parsed like requests.ram
      nodeSelector:                # optional — hard constraint
        accelerator: h100
      tolerations:                 # optional
        - key: dedicated
          operator: Equal
          value: ml
          effect: NoSchedule
      affinity: ["ai/parameter-server"]      # optional, soft
      antiAffinity: ["ai/trainer"]           # optional, soft
      topologySpread:                        # optional, soft
        maxSkew: 1
        topologyKey: zone
      gang: training-job                     # optional shorthand, see §3.2
      usage: { ... }                         # optional, see §3.3
    - name: inference
      requests: { cpu: 4, gpu: 1 }
      gpuMilli: 500                          # optional, see §3.4
      arrival: 17                            # optional, see §3.5

groups:                                      # optional, see §3.2
  - name: training-job
    members: ["ai/trainer"]
    min_members: 3
    colocate: true
    nodeSelector:
      accelerator: h100
```

**Limits.** The optional `limits` block on a workload declaration is a closed mapping
that accepts only `ram`:

| Field | Type | Required | Default |
|---|---|---|---|
| `ram` | memory quantity (GiB) | no | absent |

`limits.ram` parses like `requests.ram` (§1). An unknown key inside `limits` is an error
that names the incorrect key. When `--pack-memory-by limit` is used, each Pod packs at
`max(requests.ram, limits.ram)` (with a warning and fallback to `requests.ram` if
`limits.ram` is absent). When any workload declares `limits.ram`, the Blueprint
document reports per-node `memoryLimits` (§4).

### 3.1 Replica unrolling

A declaration with `replicas: n` becomes `n` independent pods. Names are
`<name>-0000`, `<name>-0001`, … when `n > 1`, and `<name>-0` when `n == 1`. The pod
identity used everywhere else — blueprint keys, affinity targets, `kuberina check` output — is
`namespace/podname` after unrolling.

### 3.1.1 Affinity targets

Each entry in `affinity` or `antiAffinity` names other pods, in one of two forms:

| Form | Example | Names |
|---|---|---|
| Declaration | `ai/trainer` | every replica of the declaration `trainer` in namespace `ai` |
| Unrolled identity | `ai/trainer-0003` | the one pod with that identity |

A target is resolved as a declaration first, then as an unrolled identity. A target that
matches neither, including a name without a namespace such as `trainer`, is an error
that names the offending value and both accepted forms. A pod is never its own target:
an anti-affinity rule that names the pod's own declaration applies between its
replicas.

Both rules are soft and follow the Kubernetes `podAffinity` and `podAntiAffinity`
semantics, with the node as the topology domain:

| Rule | Satisfied when | One violation is |
|---|---|---|
| `affinity` entry | the pod shares a node with at least one pod the entry names | one entry with no named pod on the pod's node |
| `antiAffinity` entry | the pod shares a node with none of the pods the entry names | one pair of pods on the same node; a pair named from both sides counts once |

For example, `affinity: ["ai/trainer"]` on a parameter server is satisfied by one
trainer replica on its node. It does not require every replica there.

Earlier releases matched targets against bare pod names, so no target in either form
matched, and affinity and anti-affinity had no effect on any plan (issue #26).

### 3.1.2 Topology spread

The optional `topologySpread` block on a workload declaration asks the planner to
distribute replicas across topology domains.

| Field | Type | Required | Default |
|---|---|---|---|
| `maxSkew` | integer ≥ 0 | yes | — |
| `topologyKey` | string (non-empty) | yes | — |

An empty `topologyKey` is an error that names the Pod and the field.

**Domain mapping.** Each `topologyKey` maps a node to a domain string as follows:

| `topologyKey` | Resolved domain value |
|---|---|
| `zone`, `topology.kubernetes.io/zone` | `node.zone`, or `node.labels["topology.kubernetes.io/zone"]` when `node.zone` is empty |
| `rack`, `topology.kubernetes.io/rack`, `kuberina.io/rack` | `node.rack`, or `node.labels["topology.kubernetes.io/rack"]`, or `node.labels["kuberina.io/rack"]` |
| `kubernetes.io/hostname` | `node.labels["kubernetes.io/hostname"]`, or `node.name` when the label is empty |
| any other non-empty key | `node.labels[topologyKey]` |

**Semantics.** A spread group is identified by `(namespace, declaration_base_name,
topologyKey)`. Every node with a non-empty domain value belongs to the domain set, and
a domain with zero placed Pods of that group has count `0`. An unplaced Pod is not
counted in any domain. Let `skew = max_count - min_count` across the domain set. The
rule is soft: its penalty for one group is `max(0, skew - maxSkew)`.

### 3.2 Gangs

A gang is placed all-or-nothing. There are two ways to declare one, and they interoperate.

**Inline shorthand.** `gang: <name>` on a declaration enrols all of its replicas.
Every pod carrying the same name forms one group, `min_members` equals the full
membership, and `colocate` is false. This is unchanged from earlier releases.

**Explicit block.** A `groups:` entry states the same thing and can say more:

| Field | Type | Required | Default |
|---|---|---|---|
| `name` | string | yes | — |
| `members` | list[string], each `namespace/name` | yes | — |
| `min_members` | integer | no | number of resolved members |
| `colocate` | boolean | no | `false` |
| `nodeSelector` | map[string]string | no | `{}` |

`members` names *declarations*, not unrolled replicas: listing `ai/trainer` enrols all
four replicas. A member that matches no declaration is an error naming the offending
value. `min_members` must lie in `1..=len(members)`; anything else is an error stating
the admissible range. A pod may belong to at most one group, and a pod claimed by both
an inline `gang:` and a `groups:` entry is an error rather than a silent winner.

When a name appears in both forms, the explicit block wins — otherwise auto-grouping
would rebuild the gang with the shorthand's defaults and discard `min_members` and
`colocate`.

**Semantics.** `min_members` is the smallest admissible gang: the fitness function
penalizes a placement that admits fewer members than this. `colocate: true` requires
every member on one node. Both were reachable only from unit tests before IR v1
(issue #9).

### 3.3 Workload usage

The `usage` block is optional. A telemetry producer — such as a Prometheus export,
VPA recommendations, or a `kubectl top` snapshot — uses `usage` to record steady-state
consumption in the same file as the workload declarations. There is no `observed` alias;
an input document that uses `observed` fails the parse and names `observed`.

```yaml
usage:
  window: 720h                     # retention that the statistics cover
  p50:  { cpu: 0.9, ram: 3Gi }
  p95:  { cpu: 2.4, ram: 5Gi }
  p99:  { cpu: 3.1, ram: 6Gi }
  peak: { cpu: 4.6, ram: 7Gi }
  exceeded_request_fraction: 0.004
```

| Field | Type | Required | Default |
|---|---|---|---|
| `window` | string | no | `""` |
| `p50`, `p95`, `p99`, `peak` | resource block | no | absent |
| `exceeded_request_fraction` | float in `[0, 1]` | no | `0.0` |

Each percentile is a full resource block and parses like `requests`. An absent
percentile stays absent and does not become zero. `exceeded_request_fraction` records
how often usage exceeds the request: a workload whose `p99` is below its request can
still exceed that request during short spikes. When `--pack-memory-by usage-p99` or
`--pack-memory-by usage-peak` is used, each Pod packs at `max(requests.ram,
usage.p99.ram)` or `max(requests.ram, usage.peak.ram)`, and keeps `requests.ram` when
that percentile is absent.

### 3.4 GPU devices

A GPU-sharing device plugin lets several Pods share one GPU, each taking a fraction of
it. Summing GPU per node cannot tell whether such a Pod fits. For example, a node with 8
GPUs, each 60% used, has 3.2 GPUs free in total, yet no single device has room for a Pod
that needs half a GPU. The `gpuMilli` field on a declaration and the `gpuDevices` field
on a node (§2) state the problem per device.

| Field | Type | Required | Default |
|---|---|---|---|
| `gpuMilli` | integer in `1..=1000` | no | 1000 |

A _milli-GPU_ is one thousandth of a device. With `gpuMilli: m`, the declaration's
`requests.gpu` counts devices, each Pod needs `m` milli-GPU on each of them, and its
GPU demand is `gpu × m / 1000` devices. For example, `requests: { gpu: 1 }` with
`gpuMilli: 500` is half a GPU, and `requests: { gpu: 2 }` without `gpuMilli` is two
whole GPUs. With `gpuMilli`, `requests.gpu` must be a whole number of at least 1, and
any other value is an error that names the Pod and the value.

**Semantics.** The Pods placed on a node with `gpuDevices: n` fit when each Pod can be
given `requests.gpu` distinct devices so that, on every device, the `gpuMilli` of the
Pods that use it sums to at most 1,000. A Pod without `gpuMilli` uses whole devices. This
check comes in addition to the per-node sum of `allocatable`. On a node without
`gpuDevices`, `gpuMilli` changes only the GPU demand in that sum.

A planner may decline a placement that fits by this rule, because finding a device
assignment is itself a packing problem. It must not accept a placement that does not
fit. The blueprint names a node for each Pod and no device: on a real cluster, the
device plugin chooses the device.

A Pod with a fractional `requests.gpu` and no `gpuMilli` cannot be checked per device.
Such a Pod is an error, naming the Pod and the value, when any node declares
`gpuDevices`.

### 3.5 Arrival order

A benchmark that replays a scheduler trace offers Pods one at a time, in a fixed order.
The `arrival` field states that order, so that a planner can admit Pods in the same
order (§4.1).

| Field | Type | Required | Default |
|---|---|---|---|
| `arrival` | integer ≥ 0 | no | absent |

Pods arrive in increasing `arrival`. The replicas of one declaration arrive one after
another, in replica order. For example, a declaration with `replicas: 3` and
`arrival: 5` offers `<name>-0000`, `<name>-0001`, and `<name>-0002` in that order, all
before a declaration with `arrival: 6`. Two declarations with the same `arrival` are an
error that names both.

Under `in-order` admission (§4.1), the planner admits Pods in this order, and a
declaration without `arrival` is an error that names the declaration. Under `free`
admission and without admission, `arrival` changes nothing: the planner builds its
initial placement from the declarations alone so that benchmark inputs with `arrival`
plan identically to manifest inputs without it.

---

## 4. Blueprint document

The output of `kuberina-engine`, and the input to `kuberina check` and `kuberina render`.

```yaml
apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: true
  pods: 2714
  activeNodes: 540
solution:
  ai/trainer-0000: gpu-008
  ai/trainer-0001: gpu-008
  edge/api-gateway-0: std-114
```

| Field | Type | Meaning |
|---|---|---|
| `metadata.feasible` | boolean | false when the plan breaches real capacity; such a file is written for inspection and must not be applied |
| `metadata.pods` | integer | number of entries in `solution`, for a cheap integrity check |
| `metadata.activeNodes` | integer | distinct nodes used |
| `metadata.admission` | string, optional | `in-order` or `free` when the planner was allowed to leave Pods unplaced (§4.1); absent otherwise |
| `metadata.unplaced` | integer, optional | number of entries in `unplaced`; present with `metadata.admission` |
| `metadata.packMemoryBy` | string, optional | `usage-p99`, `usage-peak`, or `limit` when a non-default `--pack-memory-by` mode was used; absent for `request` (default) |
| `solution` | map[string]string | `namespace/podname` → node name, one entry per placed pod |
| `unplaced` | list[string], optional | identities of the Pods the planner declined; present with `metadata.admission` |
| `memoryLimits` | map[string]object, optional | per-node memory-limit summary keyed by active node name (sorted alphabetically); present when any workload declares `limits.ram` |

Every unrolled Pod appears exactly once, either in `solution` or in `unplaced`. Without
`metadata.admission`, `unplaced` is absent and `solution` holds every Pod.

When `memoryLimits` is present, it contains `{}` if zero nodes are active, or one entry
per active node with these fields:

| Field | Type | Meaning |
|---|---|---|
| `limits` | float (GiB) | sum of `limits.ram` for all Pods placed on the node (`0` for Pods without `limits.ram`) |
| `allocatable` | float (GiB) | net node `allocatable.ram` after DaemonSet subtraction (Phase 0) |
| `overcommitted` | boolean | `true` when `limits` exceeds `allocatable` |

Example with `--pack-memory-by usage-p99` and `limits.ram`:

```yaml
apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: true
  pods: 2
  activeNodes: 1
  packMemoryBy: usage-p99
solution:
  ai/worker-0000: gpu-008
  ai/worker-0001: gpu-008
memoryLimits:
  gpu-008:
    limits: 160
    allocatable: 128
    overcommitted: true
```

An infeasible blueprint additionally carries a comment banner at the top of the file.
Consumers must treat `metadata.feasible: false` as refusal to apply, not as a warning.
A blueprint that declines Pods and breaches no capacity is `feasible: true`.

### 4.1 Admission

When demand exceeds capacity, a planner may be allowed to leave Pods unplaced. There
are two modes:

| Mode | The planner may | Used for |
|---|---|---|
| `free` | choose any set of Pods to place | the best result an offline planner finds |
| `in-order` | decide Pod by Pod in `arrival` order (§3.5); a rejected Pod stays rejected, and the next Pod is tried | comparison with an online scheduler that sees the same order |

**In-order rule.** Pod *i* is admitted if, and only if, the Pods admitted before it,
together with *i*, can be placed. The planner may move Pods it admitted earlier. Because
deciding whether a set of Pods can be placed is itself a packing problem, a planner may
reject a Pod that a better re-packing could admit. The rule is checked in this form: no
unplaced Pod *i* can take the place of a placed Pod *j* that arrived after it. Taking
the place means removing *j* from its node and adding *i* there without breaking a
capacity, device (§3.4), selector, or taint constraint.

For example, a node with 8 GPUs holds Pods A (5 GPUs, arrival 1) and C (1 GPU,
arrival 3), and Pod B (4 GPUs, arrival 2) is unplaced. The rule holds: removing C leaves
3 GPUs free, too few for B. If A needed 4 GPUs and C needed 2, removing C would leave 4
GPUs free. B could then take the place of C, so that blueprint breaks the rule.

`kuberina render` refuses a blueprint with unplaced Pods: admission serves
benchmarks, and a partial plan is not applied to a cluster.

---

## 5. Compatibility

**Forward.** A v1 reader rejects a document using a field added in a later v1.x
release. Upgrade the reader before the producer.

**Backward.** Files written before IR v1 was declared parse unchanged: they simply omit
the header. The only breaking correction is that a document containing an unrecognized
key now fails instead of silently losing that key.

**Toward v2.** A change that alters the meaning, unit, default or requiredness of any
field above, or the shape of any document, requires `apiVersion: kuberina.io/v2` and a
successor to this specification. When that happens, `kuberina-engine` reads v1 for at
least one further minor release and `kuberina` gains a conversion path.

---

## 6. Worked example

A minimal but complete pair, exercising gangs, limits, and usage.

```yaml
# infra.yaml
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: gpu-a
    zone: az-1
    labels: { accelerator: h100 }
    allocatable: { cpu: 64, ram: 256Gi, gpu: 8 }
  - name: gpu-b
    zone: az-2
    labels: { accelerator: h100 }
    allocatable: { cpu: 64, ram: 256Gi, gpu: 8 }
daemonsets:
  - name: node-exporter
    resources: { cpu: 0.1, ram: 128Mi }
```

```yaml
# workloads.yaml
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 4
      requests: { cpu: 8, gpu: 1, ram: 32Gi }
      limits: { ram: 64Gi }
      nodeSelector: { accelerator: h100 }
      usage:
        window: 720h
        p95: { cpu: 6.1, ram: 28Gi }
        exceeded_request_fraction: 0.0
groups:
  - name: training-job
    members: ["ai/trainer"]
    min_members: 3
    colocate: true
```

This declares four pods that must land together on one H100 node, will still be
admitted if only three fit, sets a 64 GiB memory limit, and records one month of
usage metrics.
