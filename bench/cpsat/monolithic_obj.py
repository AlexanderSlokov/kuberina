"""Objective builder for symmetry-broken monolithic CP-SAT models.

Mirrors Kuberina's fitness weights (`w_node=10`, `w_frag=1`, `w_aff=5`, `w_spread=3`)
and free-admission dominance (`per_pod` beats freeing any node, 1 milli-GPU beats
multiple zero-GPU Pods, matching `engine/src/unplaced_term.rs`).
"""

from __future__ import annotations

from collections.abc import Mapping

from cpsat.ir_model import ClusterInstance, PodSpec, TopologySpreadGroup
from cpsat.quantity import MILLI_PER_GPU
from cpsat.solver_port import CpSatPort, ExprLike, VarLike

WEIGHT_NODE = 10
WEIGHT_AFFINITY = 5
WEIGHT_SPREAD = 3
WEIGHT_FRAG = 1
GPU_DOMINANCE_PER_UNIT = 32_000
MAX_OBJECTIVE_BUDGET = 10**14
PAIRWISE_ANTI_AFFINITY_LIMIT = 500


def attach_objective(
    port: CpSatPort,
    instance: ClusterInstance,
    x_vars: Mapping[tuple[int, int], VarLike],
    placed_vars: Mapping[int, VarLike],
    active_vars: Mapping[int, VarLike],
    admission: str | None,
    include_soft_affinity: bool,
    include_soft_spread: bool,
) -> None:
    """Add Kuberina-aligned minimization objective terms to `port`.

    Example:
        attach_objective(port, instance, x_vars, placed, active, "free", True, True)
    """
    terms: list[ExprLike] = [WEIGHT_NODE * var for var in active_vars.values()]
    if include_soft_affinity:
        terms.extend(_affinity_penalty_terms(port, instance, x_vars))
    if include_soft_spread:
        terms.extend(_spread_penalty_terms(port, instance, x_vars))
    if admission == "free":
        terms.extend(_unplaced_penalty_terms(instance, placed_vars))
    if terms:
        port.minimize(sum(terms))


def _affinity_penalty_terms(
    port: CpSatPort,
    instance: ClusterInstance,
    x_vars: Mapping[tuple[int, int], VarLike],
) -> list[ExprLike]:
    by_pod_nodes = _index_pod_nodes(x_vars)
    terms: list[ExprLike] = []
    for pod_idx, pod in enumerate(instance.pods):
        terms.extend(_pod_affinity_terms(port, pod_idx, pod, x_vars, by_pod_nodes))
    total_pairs = sum(len(pod.anti_affinity_indices) for pod in instance.pods)
    if total_pairs <= PAIRWISE_ANTI_AFFINITY_LIMIT:
        for pod_idx, pod in enumerate(instance.pods):
            terms.extend(_pod_anti_affinity_terms(port, pod_idx, pod, x_vars, by_pod_nodes))
        return terms
    terms.extend(_compact_anti_affinity_terms(port, instance, x_vars, by_pod_nodes))
    return terms


def _compact_anti_affinity_terms(
    port: CpSatPort,
    instance: ClusterInstance,
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> list[ExprLike]:
    by_decl: dict[str, list[int]] = {}
    for idx, pod in enumerate(instance.pods):
        by_decl.setdefault(pod.declaration, []).append(idx)
    edges = _collect_declaration_anti_edges(instance)
    terms: list[ExprLike] = []
    for e_idx, (decl_a, decl_b) in enumerate(sorted(edges)):
        if decl_a == decl_b:
            terms.extend(_self_anti_terms(port, e_idx, by_decl[decl_a], x_vars, by_pod_nodes))
            continue
        terms.extend(_cross_anti_terms(port, e_idx, by_decl[decl_a], by_decl[decl_b], x_vars, by_pod_nodes))
    return terms


def _collect_declaration_anti_edges(instance: ClusterInstance) -> set[tuple[str, str]]:
    edges: set[tuple[str, str]] = set()
    for pod in instance.pods:
        for other_idx in pod.anti_affinity_indices:
            other_decl = instance.pods[other_idx].declaration
            lo, hi = (pod.declaration, other_decl) if pod.declaration <= other_decl else (other_decl, pod.declaration)
            edges.add((lo, hi))
    return edges


def _group_vars_by_node(
    pod_indices: list[int],
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> dict[int, list[VarLike]]:
    by_node: dict[int, list[VarLike]] = {}
    for p in pod_indices:
        for n in by_pod_nodes.get(p, ()):
            by_node.setdefault(n, []).append(x_vars[(p, n)])
    return by_node


def _self_anti_terms(
    port: CpSatPort,
    e_idx: int,
    pod_indices: list[int],
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> list[ExprLike]:
    terms: list[ExprLike] = []
    for n, node_vars in _group_vars_by_node(pod_indices, x_vars, by_pod_nodes).items():
        if len(node_vars) < 2:
            continue
        excess = port.new_int_var(0, len(node_vars) - 1, f"aex_{e_idx}_{n}")
        port.add(sum(node_vars) - 1 <= excess)
        terms.append(WEIGHT_AFFINITY * excess)
    return terms


def _cross_anti_terms(
    port: CpSatPort,
    e_idx: int,
    pods_a: list[int],
    pods_b: list[int],
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> list[ExprLike]:
    map_a = _group_vars_by_node(pods_a, x_vars, by_pod_nodes)
    map_b = _group_vars_by_node(pods_b, x_vars, by_pod_nodes)
    terms: list[ExprLike] = []
    for n in sorted(set(map_a).intersection(map_b)):
        has_a = port.new_bool_var(f"aa_{e_idx}_{n}")
        has_b = port.new_bool_var(f"ab_{e_idx}_{n}")
        clash = port.new_bool_var(f"ac_{e_idx}_{n}")
        port.add(sum(map_a[n]) <= len(map_a[n]) * has_a)
        port.add(sum(map_b[n]) <= len(map_b[n]) * has_b)
        port.add(has_a + has_b - 1 <= clash)
        terms.append(WEIGHT_AFFINITY * clash)
    return terms


def _index_pod_nodes(x_vars: Mapping[tuple[int, int], VarLike]) -> dict[int, list[int]]:
    by_pod: dict[int, list[int]] = {}
    for pod_idx, node_idx in x_vars:
        by_pod.setdefault(pod_idx, []).append(node_idx)
    return by_pod


def _pod_affinity_terms(
    port: CpSatPort,
    pod_idx: int,
    pod: PodSpec,
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> list[ExprLike]:
    terms: list[ExprLike] = []
    nodes = by_pod_nodes.get(pod_idx, [])
    for rule_idx, targets in enumerate(pod.affinity_indices):
        if not targets or not nodes:
            continue
        viol = port.new_bool_var(f"aff_{pod_idx}_{rule_idx}")
        for node_idx in nodes:
            matching = [x_vars[(t, node_idx)] for t in targets if (t, node_idx) in x_vars]
            port.add(x_vars[(pod_idx, node_idx)] - sum(matching) <= viol)
        terms.append(WEIGHT_AFFINITY * viol)
    return terms


def _pod_anti_affinity_terms(
    port: CpSatPort,
    pod_idx: int,
    pod: PodSpec,
    x_vars: Mapping[tuple[int, int], VarLike],
    by_pod_nodes: Mapping[int, list[int]],
) -> list[ExprLike]:
    terms: list[ExprLike] = []
    nodes_i = set(by_pod_nodes.get(pod_idx, []))
    for other_idx in pod.anti_affinity_indices:
        shared = sorted(nodes_i.intersection(by_pod_nodes.get(other_idx, [])))
        if not shared:
            continue
        viol = port.new_bool_var(f"anti_{pod_idx}_{other_idx}")
        for node_idx in shared:
            port.add(x_vars[(pod_idx, node_idx)] + x_vars[(other_idx, node_idx)] - 1 <= viol)
        terms.append(WEIGHT_AFFINITY * viol)
    return terms


def _spread_penalty_terms(
    port: CpSatPort,
    instance: ClusterInstance,
    x_vars: Mapping[tuple[int, int], VarLike],
) -> list[ExprLike]:
    terms: list[ExprLike] = []
    for g_idx, group in enumerate(instance.spread_groups):
        if len(group.domain_nodes) < 2:
            continue
        terms.append(WEIGHT_SPREAD * _one_spread_excess(port, g_idx, group, x_vars))
    return terms


def _one_spread_excess(
    port: CpSatPort,
    g_idx: int,
    group: TopologySpreadGroup,
    x_vars: Mapping[tuple[int, int], VarLike],
) -> VarLike:
    upper = len(group.pod_indices)
    min_c = port.new_int_var(0, upper, f"sp_min_{g_idx}")
    max_c = port.new_int_var(0, upper, f"sp_max_{g_idx}")
    for d_idx, (_dom, dom_nodes) in enumerate(group.domain_nodes.items()):
        vars_here = [
            x_vars[(p, n)]
            for p in group.pod_indices
            for n in dom_nodes
            if (p, n) in x_vars
        ]
        count = port.new_int_var(0, upper, f"sp_cnt_{g_idx}_{d_idx}")
        port.add(count == sum(vars_here))
        port.add(min_c <= count)
        port.add(count <= max_c)
    excess = port.new_int_var(0, upper, f"sp_exc_{g_idx}")
    port.add(excess >= max_c - min_c - group.max_skew)
    return excess


def _unplaced_penalty_terms(
    instance: ClusterInstance,
    placed_vars: Mapping[int, VarLike],
) -> list[ExprLike]:
    per_pod, per_milli = compute_unplaced_weights(instance)
    terms: list[ExprLike] = []
    for pod_idx, p_var in placed_vars.items():
        gpu_milli = int(round(instance.pods[pod_idx].requests.gpu * MILLI_PER_GPU))
        cost = per_pod + per_milli * gpu_milli
        terms.append(cost * (1 - p_var))
    return terms


def compute_unplaced_weights(instance: ClusterInstance) -> tuple[int, int]:
    """Derive integer `(per_pod, per_milli_gpu)` charges mirroring `unplaced_term.rs`.

    Example:
        per_pod, per_milli = compute_unplaced_weights(instance)
    """
    largest = max((_node_cap_sum(node) for node in instance.nodes), default=0.0)
    per_pod = max(1, int(round(2.0 * (WEIGHT_NODE + WEIGHT_FRAG * largest))))
    has_gpu = any(pod.requests.gpu > 0.0 for pod in instance.pods)
    if not has_gpu:
        return per_pod, 0
    per_milli = max(1, (per_pod * GPU_DOMINANCE_PER_UNIT) // MILLI_PER_GPU)
    return _clamp_weights(instance, per_pod, per_milli)


def _node_cap_sum(node: object) -> float:
    caps = node.plan_capacity.as_tuple()  # type: ignore[attr-defined]
    total = sum(c for c in caps if c is not None)
    gpu_devs = node.gpu_devices or 0  # type: ignore[attr-defined]
    return total + float(gpu_devs)


def _clamp_weights(instance: ClusterInstance, per_pod: int, per_milli: int) -> tuple[int, int]:
    total_milli = sum(int(round(p.requests.gpu * MILLI_PER_GPU)) for p in instance.pods)
    worst = len(instance.pods) * per_pod + total_milli * per_milli
    if worst <= MAX_OBJECTIVE_BUDGET:
        return per_pod, per_milli
    # Preserve exact GPU-over-Pod dominance while staying inside OR-Tools int64 range.
    safe_pod = max(1, int(MAX_OBJECTIVE_BUDGET // max(1, len(instance.pods) + 32 * total_milli)))
    return safe_pod, 32 * safe_pod
