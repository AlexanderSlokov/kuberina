"""Deterministic stratified sub-cluster sampler for exact CP-SAT oracle runs (ADR-0004)."""

from __future__ import annotations

import math
import random
from collections.abc import Mapping

from cpsat.ir_model import labels_match
from cpsat.quantity import MILLI_PER_GPU, QuantityContext, parse_quantity


def sample_subcluster(
    infra_doc: Mapping[str, object],
    workloads_doc: Mapping[str, object],
    num_nodes: int,
    load_percent: int,
    seed: int = 42,
    strip_arrival: bool = True,
) -> tuple[dict[str, object], dict[str, object]]:
    """Sample a stratified `num_nodes` sub-cluster and workload up to `load_percent`%.

    Example:
        sub_infra, sub_workloads = sample_subcluster(infra, workloads, num_nodes=50, load_percent=130)
    """
    if num_nodes < 1:
        raise ValueError(f"num_nodes {num_nodes} is invalid; expected integer >= 1")
    if load_percent < 1:
        raise ValueError(f"load_percent {load_percent} is invalid; expected integer >= 1")
    raw_nodes = list(infra_doc.get("nodes") or [])  # type: ignore[arg-type]
    if not raw_nodes:
        raise ValueError("Infrastructure document has 0 nodes; expected at least 1 node")
    rng = random.Random(seed)
    chosen_nodes = _sample_stratified_nodes(raw_nodes, min(num_nodes, len(raw_nodes)), rng)
    sub_workloads = _sample_workloads(workloads_doc, chosen_nodes, load_percent, rng, strip_arrival)
    sub_infra: dict[str, object] = {
        "apiVersion": infra_doc.get("apiVersion", "kuberina.io/v1"),
        "kind": "Infrastructure",
        "nodes": chosen_nodes,
    }
    if infra_doc.get("daemonsets"):
        sub_infra["daemonsets"] = list(infra_doc["daemonsets"])  # type: ignore[arg-type]
    return sub_infra, sub_workloads


def _sample_stratified_nodes(
    raw_nodes: list[Mapping[str, object]], target: int, rng: random.Random
) -> list[dict[str, object]]:
    if target >= len(raw_nodes):
        return [dict(n) for n in raw_nodes]
    strata: dict[tuple[object, str], list[dict[str, object]]] = {}
    for node in raw_nodes:
        labels = node.get("labels") or {}
        key = (node.get("gpuDevices"), str(labels.get("gpu-model", "")))  # type: ignore[union-attr]
        strata.setdefault(key, []).append(dict(node))
    return _allocate_proportional(strata, target, len(raw_nodes), rng)


def _allocate_proportional(
    strata: dict[tuple[object, str], list[dict[str, object]]],
    target: int,
    total_nodes: int,
    rng: random.Random,
) -> list[dict[str, object]]:
    ordered_keys = sorted(strata, key=str)
    quotas: dict[tuple[object, str], int] = {}
    remainders: list[tuple[float, tuple[object, str]]] = []
    for key in ordered_keys:
        rng.shuffle(strata[key])
        exact = target * len(strata[key]) / total_nodes
        base = math.floor(exact)
        quotas[key] = min(base, len(strata[key]))
        remainders.append((exact - base, key))
    _distribute_remainder(quotas, strata, remainders, target)
    chosen: list[dict[str, object]] = []
    for key in ordered_keys:
        chosen.extend(strata[key][: quotas[key]])
    return chosen


def _distribute_remainder(
    quotas: dict[tuple[object, str], int],
    strata: Mapping[tuple[object, str], list[dict[str, object]]],
    remainders: list[tuple[float, tuple[object, str]]],
    target: int,
) -> None:
    short = target - sum(quotas.values())
    for _rem, key in sorted(remainders, key=lambda item: (-item[0], str(item[1]))):
        if short <= 0:
            break
        if quotas[key] < len(strata[key]):
            quotas[key] += 1
            short -= 1


def _sample_workloads(
    workloads_doc: Mapping[str, object],
    chosen_nodes: list[dict[str, object]],
    load_percent: int,
    rng: random.Random,
    strip_arrival: bool,
) -> dict[str, object]:
    gpu_cap_milli = sum(_node_gpu_milli(n) for n in chosen_nodes)
    use_gpu = gpu_cap_milli > 0
    budget = (gpu_cap_milli if use_gpu else sum(_node_cpu_milli(n) for n in chosen_nodes)) * load_percent // 100
    candidates = _flatten_eligible_declarations(workloads_doc, chosen_nodes, strip_arrival)
    rng.shuffle(candidates)
    selected: dict[str, list[dict[str, object]]] = {}
    used = 0
    for ns, decl in candidates:
        cost = _decl_demand_milli(decl, use_gpu)
        if used + cost > budget and used > 0:
            continue
        selected.setdefault(ns, []).append(decl)
        used += cost
        if used >= budget:
            break
    return {
        "apiVersion": workloads_doc.get("apiVersion", "kuberina.io/v1"),
        "kind": "Workloads",
        "namespaces": selected,
    }


def _flatten_eligible_declarations(
    workloads_doc: Mapping[str, object],
    chosen_nodes: list[dict[str, object]],
    strip_arrival: bool,
) -> list[tuple[str, dict[str, object]]]:
    ns_map = workloads_doc.get("namespaces") or {}
    node_labels = [dict(n.get("labels") or {}) for n in chosen_nodes]  # type: ignore[arg-type]
    out: list[tuple[str, dict[str, object]]] = []
    for ns in sorted(ns_map):  # type: ignore[attr-defined]
        for raw_decl in ns_map[ns]:  # type: ignore[index]
            decl = {k: v for k, v in raw_decl.items() if not (strip_arrival and k == "arrival")}
            sel = {str(k): str(v) for k, v in (decl.get("nodeSelector") or {}).items()}
            if any(labels_match(lbl, sel) for lbl in node_labels):
                out.append((str(ns), decl))
    return out


def _node_gpu_milli(node: Mapping[str, object]) -> int:
    devs = node.get("gpuDevices")
    if isinstance(devs, int) and not isinstance(devs, bool):
        return devs * MILLI_PER_GPU
    alloc = node.get("allocatable") or {}
    return int(round(parse_quantity(alloc.get("gpu", 0), QuantityContext.CPU) * MILLI_PER_GPU))  # type: ignore[union-attr]


def _node_cpu_milli(node: Mapping[str, object]) -> int:
    alloc = node.get("allocatable") or {}
    return int(round(parse_quantity(alloc.get("cpu", 0), QuantityContext.CPU) * 1000))  # type: ignore[union-attr]


def _decl_demand_milli(decl: Mapping[str, object], use_gpu: bool) -> int:
    replicas = int(decl.get("replicas", 1))
    req = decl.get("requests") or {}
    if use_gpu:
        gpu = parse_quantity(req.get("gpu", 0), QuantityContext.CPU)  # type: ignore[union-attr]
        milli = int(decl.get("gpuMilli", MILLI_PER_GPU))
        return int(round(replicas * gpu * milli))
    cpu = parse_quantity(req.get("cpu", 0), QuantityContext.CPU)  # type: ignore[union-attr]
    return int(round(replicas * cpu * 1000))
