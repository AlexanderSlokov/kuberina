"""Pod group, residual gang locking, hint, and fixed-assignment helpers for CP-SAT."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from cpsat.ir_model import ClusterInstance, NodeSpec, PodGroupSpec
from cpsat.quantity import MILLI_PER_GPU
from cpsat.solver_port import CpSatPort, VarLike


class GroupModelState(Protocol):
    """Subset of monolithic solver state needed for group, hint, and fix rules."""

    port: CpSatPort
    x_vars: dict[tuple[int, int], VarLike]
    placed_vars: dict[int, VarLike]
    active_vars: dict[int, VarLike]
    card_load_vars: dict[tuple[int, int], VarLike]
    partial_dev_vars: dict[tuple[int, int, int], VarLike]
    has_frac_vars: dict[tuple[int, int], VarLike]
    pod_eligible: dict[int, list[int]]


def add_group_constraints(
    state: GroupModelState,
    instance: ClusterInstance,
    target_pods: tuple[int, ...],
    target_nodes: tuple[int, ...],
    admission: str | None,
    prior_assignment: Mapping[int, int] | None = None,
) -> bool:
    """Add all-or-nothing group rules, honoring `prior_assignment` during residual runs.

    Returns `True` when the instance is proven infeasible before invoking CP-SAT.

    Example:
        infeasible = add_group_constraints(state, instance, pods, nodes, "free", prior)
    """
    pod_set = set(target_pods)
    for g_idx, group in enumerate(instance.groups):
        present = [p for p in group.pod_indices if p in pod_set]
        if not present:
            continue
        prior_placed = [
            (p, prior_assignment[p])
            for p in group.pod_indices
            if prior_assignment and p in prior_assignment
        ]
        if prior_placed:
            if _add_residual_group(state, group, present, prior_placed, admission):
                return True
            continue
        if _add_full_group(state, instance, g_idx, group, present, target_nodes, admission):
            return True
    return False


def apply_hints_and_fixed_assignment(
    state: GroupModelState,
    instance: ClusterInstance,
    hint_assignment: Mapping[int, int] | None,
    fix_assignment: Mapping[int, int] | None,
) -> bool:
    """Apply warm-start hints or lock every Pod to `fix_assignment`.

    Returns `True` when `fix_assignment` places a Pod on an ineligible node.

    Example:
        invalid = apply_hints_and_fixed_assignment(state, instance, hint=phase1, fix=None)
    """
    if hint_assignment is not None:
        _apply_hints(state, instance, hint_assignment)
    if fix_assignment is not None:
        return _apply_fixed_assignment(state, fix_assignment)
    return False


def _add_residual_group(
    state: GroupModelState,
    group: PodGroupSpec,
    present: list[int],
    prior_placed: list[tuple[int, int]],
    admission: str | None,
) -> bool:
    remaining_min = max(0, group.min_members - len(prior_placed))
    if remaining_min > 0:
        if admission is None and len(present) < remaining_min:
            return True
        g_active = state.port.new_bool_var(f"grem_{group.name}")
        if admission is None:
            state.port.add(g_active == 1)
        state.port.add(sum(state.placed_vars[p] for p in present) >= remaining_min * g_active)
        for p in present:
            state.port.add(state.placed_vars[p] <= g_active)
    if not group.colocate:
        return False
    return _lock_residual_colocate(state, present, prior_placed, admission)


def _lock_residual_colocate(
    state: GroupModelState,
    present: list[int],
    prior_placed: list[tuple[int, int]],
    admission: str | None,
) -> bool:
    prior_nodes = {node_idx for _p, node_idx in prior_placed}
    if len(prior_nodes) != 1:
        return True
    locked_node = next(iter(prior_nodes))
    for p in present:
        if locked_node not in state.pod_eligible[p] and admission is None:
            return True
        for n in state.pod_eligible[p]:
            if n != locked_node:
                state.port.add(state.x_vars[(p, n)] == 0)
    return False


def _add_full_group(
    state: GroupModelState,
    instance: ClusterInstance,
    g_idx: int,
    group: PodGroupSpec,
    present: list[int],
    target_nodes: tuple[int, ...],
    admission: str | None,
) -> bool:
    g_active = state.port.new_bool_var(f"gact_{g_idx}")
    if admission is None:
        state.port.add(g_active == 1)
    state.port.add(sum(state.placed_vars[p] for p in present) >= group.min_members * g_active)
    for p in present:
        state.port.add(state.placed_vars[p] <= g_active)
    if not group.colocate:
        return False
    return _add_colocate_constraints(state, instance, g_idx, group, present, target_nodes, g_active, admission)


def _add_colocate_constraints(
    state: GroupModelState,
    instance: ClusterInstance,
    g_idx: int,
    group: PodGroupSpec,
    present: list[int],
    target_nodes: tuple[int, ...],
    g_active: VarLike,
    admission: str | None,
) -> bool:
    common_nodes = _colocate_candidate_nodes(state, instance, group, present, target_nodes)
    if not common_nodes:
        if admission is None:
            return True
        state.port.add(g_active == 0)
        return False
    g_nodes = {n: state.port.new_bool_var(f"gn_{g_idx}_{n}") for n in common_nodes}
    state.port.add(sum(g_nodes.values()) == g_active)
    for p in present:
        for n in state.pod_eligible[p]:
            state.port.add(state.x_vars[(p, n)] <= g_nodes[n] if n in g_nodes else state.x_vars[(p, n)] == 0)
    return False


def _colocate_candidate_nodes(
    state: GroupModelState,
    instance: ClusterInstance,
    group: PodGroupSpec,
    present: list[int],
    target_nodes: tuple[int, ...],
) -> list[int]:
    union_eligible: set[int] = set()
    for p in present:
        union_eligible.update(state.pod_eligible[p])
    if len(present) == group.min_members:
        common = set(target_nodes)
        for p in present:
            common.intersection_update(state.pod_eligible[p])
        return sorted(common)
    return [n for n in sorted(union_eligible) if _node_matches_group(instance.nodes[n], group)]


def _node_matches_group(node: NodeSpec, group: PodGroupSpec) -> bool:
    return all(node.labels.get(k) == v for k, v in group.node_selector.items())


def _apply_hints(state: GroupModelState, instance: ClusterInstance, hint: Mapping[int, int]) -> None:
    active_nodes = set(hint.values())
    for p, p_var in state.placed_vars.items():
        state.port.add_hint(p_var, 1 if p in hint else 0)
    for (p, n), x_var in state.x_vars.items():
        state.port.add_hint(x_var, 1 if hint.get(p) == n else 0)
    for n, a_var in state.active_vars.items():
        state.port.add_hint(a_var, 1 if n in active_nodes else 0)
    _apply_card_hints(state, instance, hint)


def _apply_card_hints(state: GroupModelState, instance: ClusterInstance, hint: Mapping[int, int]) -> None:
    by_node: dict[int, list[int]] = {}
    for p, n in hint.items():
        pod = instance.pods[p]
        if pod.gpu_devices > 0 and pod.gpu_milli < MILLI_PER_GPU:
            by_node.setdefault(n, []).append(p)
    for n, node in enumerate(instance.nodes):
        if node.gpu_devices is None or (n, 0) not in state.card_load_vars:
            continue
        _hint_one_node_cards(state, instance, n, node.gpu_devices, by_node.get(n, []))


def _hint_one_node_cards(
    state: GroupModelState,
    instance: ClusterInstance,
    node_idx: int,
    num_cards: int,
    frac_pods: list[int],
) -> None:
    ordered_pods = sorted(frac_pods, key=lambda p: (-instance.pods[p].gpu_milli, p))
    loads = [0] * num_cards
    placements: dict[int, list[int]] = {}
    for p in ordered_pods:
        pod = instance.pods[p]
        if pod.gpu_devices >= num_cards:
            loads = [ld + pod.gpu_milli for ld in loads]
            continue
        chosen = _best_fit_cards(loads, pod.gpu_devices, pod.gpu_milli)
        for d in chosen:
            loads[d] += pod.gpu_milli
        placements[p] = chosen
    order = sorted(range(num_cards), key=lambda d: (-loads[d], d))
    rank = {orig: new_pos for new_pos, orig in enumerate(order)}
    for new_pos, orig in enumerate(order):
        state.port.add_hint(state.card_load_vars[(node_idx, new_pos)], min(MILLI_PER_GPU, loads[orig]))
        if (node_idx, new_pos) in state.has_frac_vars:
            state.port.add_hint(state.has_frac_vars[(node_idx, new_pos)], 1 if loads[orig] > 0 else 0)
    for p, chosen in placements.items():
        mapped = {rank[d] for d in chosen}
        for d in range(num_cards):
            if (p, node_idx, d) in state.partial_dev_vars:
                state.port.add_hint(state.partial_dev_vars[(p, node_idx, d)], 1 if d in mapped else 0)


def _best_fit_cards(loads: list[int], count: int, milli: int) -> list[int]:
    viable = sorted(
        (d for d, ld in enumerate(loads) if MILLI_PER_GPU - ld >= milli),
        key=lambda d: (MILLI_PER_GPU - loads[d], d),
    )
    if len(viable) >= count:
        return viable[:count]
    return sorted(range(len(loads)), key=lambda d: (loads[d], d))[:count]


def _apply_fixed_assignment(state: GroupModelState, fixed: Mapping[int, int]) -> bool:
    for p in state.placed_vars:
        if p in fixed and (p, fixed[p]) not in state.x_vars:
            return True
        state.port.add(state.placed_vars[p] == (1 if p in fixed else 0))
    for (p, n), x_var in state.x_vars.items():
        state.port.add(x_var == (1 if fixed.get(p) == n else 0))
    return False
