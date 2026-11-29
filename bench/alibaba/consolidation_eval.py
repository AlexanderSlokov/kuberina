"""Build manifest-clean consolidation prefixes and score online baselines (backlog X-14).

Experiment 1 compares Kuberina against FGD, Best-Fit, and Random at 60%, 70%, 80%, and
90% arrived GPU demand, where 100% of Pods fit (`unplaced = 0`). Declarations omit
`arrival` so Kuberina plans pure pre-deployment manifests.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from alibaba.ir_documents import Declaration, Workloads
from alibaba.prefix_search import cluster_gpu_milli
from alibaba.trace_csv import TracePod, read_trace_pods
from alibaba.yaml_io import read_yaml_document, write_yaml_document

MILLI_PER_DEVICE = 1000
MIB_PER_GIB = 1024


@dataclass(frozen=True)
class ConsolidationOutcome:
    """Placement summary for one policy or Kuberina blueprint on a prefix."""

    pods_offered: int
    pods_placed: int
    pods_rejected: int
    active_nodes: int
    gpu_placed: float
    stranded_gpu: float


def slice_prefix_rows(
    sequence_rows: Sequence[Mapping[str, str]],
    capacity_milli: int,
    load_percent: int,
) -> list[dict[str, str]]:
    """Return arrival rows whose cumulative arrived GPU demand stays within `load_percent`%.

    Example:
        >>> rows = [{"pod": "ns/a-0", "gpu_milli": "600"}, {"pod": "ns/b-0", "gpu_milli": "500"}]
        >>> len(slice_prefix_rows(rows, 1000, 60))
        1
    """
    limit = capacity_milli * load_percent // 100
    running = 0
    selected: list[dict[str, str]] = []
    for row in sequence_rows:
        running += int(row["gpu_milli"])
        if running <= limit:
            selected.append(dict(row))
    return selected


def build_manifest_workloads(
    prefix_rows: Sequence[Mapping[str, str]],
    trace_pods: Mapping[str, TracePod],
) -> Workloads:
    """Build IR v1 `Workloads` for `prefix_rows` with `arrival` omitted (pure manifest).

    Example:
        >>> p = {"openb-pod-1": TracePod("openb-pod-1", 4000, 8192, 1, 500)}
        >>> w = build_manifest_workloads([{"pod": "paib-gpu/openb-pod-1-0", "source_pod": "openb-pod-1"}], p)
        >>> "arrival" in w["namespaces"]["paib-gpu"][0]
        False
    """
    namespaces: dict[str, list[Declaration]] = {}
    for row in prefix_rows:
        namespace, unrolled = row["pod"].split("/", 1)
        decl_name = unrolled.removesuffix("-0")
        pod = trace_pods[row["source_pod"]]
        namespaces.setdefault(namespace, []).append(_manifest_declaration(decl_name, pod))
    return {"apiVersion": "kuberina.io/v1", "kind": "Workloads", "namespaces": namespaces}


def _manifest_declaration(name: str, pod: TracePod) -> Declaration:
    requests: dict[str, float] = {
        "cpu": pod.cpu_milli / MILLI_PER_DEVICE,
        "ram": pod.memory_mib / MIB_PER_GIB,
    }
    decl: Declaration = {"name": name, "requests": requests}
    if pod.num_gpu:
        requests["gpu"] = pod.num_gpu
    if pod.num_gpu and pod.gpu_milli < MILLI_PER_DEVICE:
        decl["gpuMilli"] = pod.gpu_milli
    return decl


def evaluate_placement(
    prefix_rows: Sequence[Mapping[str, str]],
    assignment: Mapping[str, str],
    trace_pods: Mapping[str, TracePod],
    node_gpus: Mapping[str, int],
) -> ConsolidationOutcome:
    """Compute placed Pods, active nodes, placed GPU, and stranded GPU for `assignment`.

    Example:
        >>> p = {"p1": TracePod("p1", 4000, 8192, 1, 600)}
        >>> out = evaluate_placement([{"pod": "ns/p1-0", "source_pod": "p1"}], {"ns/p1-0": "n1"}, p, {"n1": 2})
        >>> (out.active_nodes, out.stranded_gpu)
        (1, 0.4)
    """
    by_node: dict[str, list[TracePod]] = {}
    placed_milli = 0
    for row in prefix_rows:
        node = assignment.get(row["pod"], "")
        if not node:
            continue
        tp = trace_pods[row["source_pod"]]
        by_node.setdefault(node, []).append(tp)
        placed_milli += tp.gpu_milli_total
    placed_count = sum(len(v) for v in by_node.values())
    stranded = sum(
        _stranded_milli_on_node(node_gpus[n], pods) for n, pods in by_node.items()
    )
    return ConsolidationOutcome(
        pods_offered=len(prefix_rows),
        pods_placed=placed_count,
        pods_rejected=len(prefix_rows) - placed_count,
        active_nodes=len(by_node),
        gpu_placed=round(placed_milli / MILLI_PER_DEVICE, 2),
        stranded_gpu=round(stranded / MILLI_PER_DEVICE, 2),
    )


def _stranded_milli_on_node(device_count: int, pods: Sequence[TracePod]) -> int:
    shares = sorted(
        [(p.gpu_milli if p.gpu_milli <= MILLI_PER_DEVICE else MILLI_PER_DEVICE, p.num_gpu) for p in pods if p.num_gpu > 0],
        reverse=True,
    )
    free = [MILLI_PER_DEVICE] * device_count
    for milli, count in shares:
        candidates = sorted((i for i, f in enumerate(free) if f >= milli), key=lambda i: (free[i], i))
        for dev_idx in candidates[:count]:
            free[dev_idx] -= milli
    return sum(f for f in free if 0 < f < MILLI_PER_DEVICE)


def write_prefix_workload_file(
    infra_path: Path,
    sequence_path: Path,
    pods_csv: Path,
    load_percent: int,
    out_workloads: Path,
) -> tuple[list[dict[str, str]], dict[str, TracePod], dict[str, int]]:
    """Write `out_workloads` for `load_percent`% and return rows, pods, and node GPUs."""
    infra = read_yaml_document(infra_path)
    cap_milli = cluster_gpu_milli(infra)
    node_gpus = {str(n["name"]): int(n["gpuDevices"]) for n in infra["nodes"]}  # type: ignore[index]
    with sequence_path.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    trace_pods = read_trace_pods(pods_csv)
    prefix = slice_prefix_rows(rows, cap_milli, load_percent)
    banner = f"Consolidation prefix at {load_percent}% GPU demand (`arrival` omitted)."
    write_yaml_document(build_manifest_workloads(prefix, trace_pods), out_workloads, banner)
    return prefix, trace_pods, node_gpus


def outcomes_for_prefix(
    prefix_rows: Sequence[Mapping[str, str]],
    trace_pods: Mapping[str, TracePod],
    node_gpus: Mapping[str, int],
    blueprints: Mapping[str, Path],
) -> dict[str, dict[str, int | float]]:
    """Return serialized outcomes for every policy column and every blueprint."""
    results: dict[str, dict[str, int | float]] = {}
    policy_cols = [c for c in (prefix_rows[0] if prefix_rows else {}) if c.startswith("node_")]
    for col in policy_cols:
        policy = col.removeprefix("node_")
        assigned = {r["pod"]: r[col] for r in prefix_rows if r[col]}
        results[policy] = asdict(evaluate_placement(prefix_rows, assigned, trace_pods, node_gpus))
    for label, bp_path in blueprints.items():
        bp = read_yaml_document(bp_path)
        sol = bp.get("solution") or {}
        results[label] = asdict(evaluate_placement(prefix_rows, sol, trace_pods, node_gpus))  # type: ignore[arg-type]
    return results
