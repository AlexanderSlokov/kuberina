"""Offline Baseline 1: symmetry-broken monolithic Google OR-Tools CP-SAT solver.

Formulates Kuberina IR v1 constraints directly in CP-SAT: 8D scaled resource capacities,
nodeSelector, taints/tolerations, per-device `gpuDevices`/`gpuMilli` with card load
symmetry breaking, explicit/inline `groups` gangs, and soft affinity/spread objectives.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cpsat.ir_model import CapacityVec, ClusterInstance, NodeSpec, PodGroupSpec
from cpsat.monolithic_obj import attach_objective
from cpsat.quantity import MILLI_PER_GPU, scale_capacity, scale_demand
from cpsat.solver_port import CpSatPort, SolverOutcome, VarLike, process_peak_rss_mb


@dataclass(frozen=True)
class SolveConfig:
    """Parameters controlling one monolithic CP-SAT solve."""

    time_limit_s: float = 30.0
    num_workers: int = 8
    random_seed: int = 42
    admission: str | None = None
    include_soft_affinity: bool = True
    include_soft_spread: bool = True


@dataclass(frozen=True)
class MonolithicResult:
    """Placement, per-card loads, and solver telemetry from one monolithic solve."""

    assignment: dict[int, int]
    card_loads: dict[int, list[int]]
    outcome: SolverOutcome
    build_seconds: float
    num_vars: int
    num_constraints: int
    placed_pods: int
    unplaced_pods: int
    active_nodes: int
    placed_gpu: float
    total_gpu_capacity: float


@dataclass
class _ModelState:
    port: CpSatPort
    x_vars: dict[tuple[int, int], VarLike]
    placed_vars: dict[int, VarLike]
    active_vars: dict[int, VarLike]
    card_load_vars: dict[tuple[int, int], VarLike]
    full_gpu_terms: dict[int, list[tuple[int, VarLike]]]
    partial_dev_vars: dict[tuple[int, int, int], VarLike]
    pod_eligible: dict[int, list[int]]
    node_pods: dict[int, list[int]]


def solve_monolithic(
    instance: ClusterInstance,
    config: SolveConfig,
    card_capacities: Mapping[int, list[int]] | None = None,
    node_cap_override: Mapping[int, CapacityVec] | None = None,
    pod_subset: tuple[int, ...] | None = None,
    node_subset: tuple[int, ...] | None = None,
) -> MonolithicResult:
    """Solve `instance` (or a subset with residual capacities) via monolithic CP-SAT.

    Example:
        result = solve_monolithic(instance, SolveConfig(time_limit_s=10.0, num_workers=4))
    """
    _validate_admission(config.admission)
    target_pods = pod_subset if pod_subset is not None else tuple(range(len(instance.pods)))
    target_nodes = node_subset if node_subset is not None else tuple(range(len(instance.nodes)))
    if not target_pods:
        return _empty_result(instance, config)
    t_build = time.perf_counter()
    state, forced_infeasible = _build_model(
        instance, config, target_pods, target_nodes, card_capacities, node_cap_override
    )
    build_s = round(time.perf_counter() - t_build, 4)
    if forced_infeasible:
        return _infeasible_result(instance, build_s, state.port.num_vars, state.port.num_constraints)
    outcome, value_of = state.port.solve(config.time_limit_s, config.num_workers, config.random_seed)
    return _extract_result(instance, state, outcome, value_of, build_s, target_pods, card_capacities)


def _validate_admission(admission: str | None) -> None:
    if admission not in (None, "free"):
        raise ValueError(f"admission {admission!r} is unsupported in CP-SAT; expected None or 'free'")


def _build_model(
    instance: ClusterInstance,
    config: SolveConfig,
    target_pods: tuple[int, ...],
    target_nodes: tuple[int, ...],
    card_capacities: Mapping[int, list[int]] | None,
    node_cap_override: Mapping[int, CapacityVec] | None,
) -> tuple[_ModelState, bool]:
    state = _init_model_state(instance, target_pods, target_nodes, card_capacities, node_cap_override)
    if _add_pod_linking(state, config.admission):
        return state, True
    if _add_group_constraints(state, instance, target_pods, target_nodes, config.admission):
        return state, True
    _add_node_active_and_capacity(state, instance, target_nodes, node_cap_override)
    _add_card_gpu_constraints(state, instance, target_nodes, card_capacities)
    attach_objective(
        state.port,
        instance,
        state.x_vars,
        state.placed_vars,
        state.active_vars,
        config.admission,
        config.include_soft_affinity,
        config.include_soft_spread,
    )
    return state, False


def _init_model_state(
    instance: ClusterInstance,
    target_pods: tuple[int, ...],
    target_nodes: tuple[int, ...],
    card_capacities: Mapping[int, list[int]] | None,
    node_cap_override: Mapping[int, CapacityVec] | None,
) -> _ModelState:
    port = CpSatPort()
    x_vars: dict[tuple[int, int], VarLike] = {}
    placed_vars: dict[int, VarLike] = {}
    pod_eligible: dict[int, list[int]] = {}
    node_pods: dict[int, list[int]] = {n: [] for n in target_nodes}
    for p in target_pods:
        eligible = instance.eligible_nodes(p, target_nodes, node_cap_override, card_capacities)
        pod_eligible[p] = eligible
        placed_vars[p] = port.new_bool_var(f"pl_{p}")
        for n in eligible:
            x_vars[(p, n)] = port.new_bool_var(f"x_{p}_{n}")
            node_pods[n].append(p)
    active_vars = {n: port.new_bool_var(f"act_{n}") for n in target_nodes if node_pods[n]}
    return _ModelState(port, x_vars, placed_vars, active_vars, {}, {}, {}, pod_eligible, node_pods)


def _add_pod_linking(state: _ModelState, admission: str | None) -> bool:
    for p, eligible in state.pod_eligible.items():
        if not eligible and admission is None:
            return True
        if not eligible:
            state.port.add(state.placed_vars[p] == 0)
            continue
        state.port.add(sum(state.x_vars[(p, n)] for n in eligible) == state.placed_vars[p])
        if admission is None:
            state.port.add(state.placed_vars[p] == 1)
    return False


def _add_group_constraints(
    state: _ModelState,
    instance: ClusterInstance,
    target_pods: tuple[int, ...],
    target_nodes: tuple[int, ...],
    admission: str | None,
) -> bool:
    pod_set = set(target_pods)
    for g_idx, group in enumerate(instance.groups):
        present = [p for p in group.pod_indices if p in pod_set]
        if not present:
            continue
        if _add_one_group(state, instance, g_idx, group, present, target_nodes, admission):
            return True
    return False


def _add_one_group(
    state: _ModelState,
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
    state: _ModelState,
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
    state: _ModelState,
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


def _add_node_active_and_capacity(
    state: _ModelState,
    instance: ClusterInstance,
    target_nodes: tuple[int, ...],
    node_cap_override: Mapping[int, CapacityVec] | None,
) -> None:
    for n in target_nodes:
        pods_here = state.node_pods[n]
        if not pods_here:
            continue
        act = state.active_vars[n]
        for p in pods_here:
            state.port.add(state.x_vars[(p, n)] <= act)
        state.port.add(act <= sum(state.x_vars[(p, n)] for p in pods_here))
        cap = node_cap_override[n] if node_cap_override and n in node_cap_override else instance.nodes[n].plan_capacity
        _add_8d_capacity(state, instance, n, pods_here, cap)


def _add_8d_capacity(
    state: _ModelState,
    instance: ClusterInstance,
    node_idx: int,
    pods_here: list[int],
    cap: CapacityVec,
) -> None:
    for dim_idx, cap_val in enumerate(cap.as_tuple()):
        if cap_val is None:
            continue
        cap_int = scale_capacity(cap_val)
        terms = [
            scale_demand(instance.pods[p].requests.as_tuple()[dim_idx]) * state.x_vars[(p, node_idx)]
            for p in pods_here
        ]
        nonzero = [t for p, t in zip(pods_here, terms, strict=True) if instance.pods[p].requests.as_tuple()[dim_idx] > 0.0]
        if nonzero:
            state.port.add(sum(nonzero) <= cap_int)


def _add_card_gpu_constraints(
    state: _ModelState,
    instance: ClusterInstance,
    target_nodes: tuple[int, ...],
    card_capacities: Mapping[int, list[int]] | None,
) -> None:
    for n in target_nodes:
        node = instance.nodes[n]
        if node.gpu_devices is None or not state.node_pods[n]:
            continue
        caps = (
            list(card_capacities[n])
            if card_capacities and n in card_capacities
            else [MILLI_PER_GPU] * node.gpu_devices
        )
        _add_node_cards(state, instance, n, caps)


def _add_node_cards(
    state: _ModelState,
    instance: ClusterInstance,
    node_idx: int,
    card_caps: list[int],
) -> None:
    num_cards = len(card_caps)
    gpu_pods = [p for p in state.node_pods[node_idx] if instance.pods[p].gpu_devices > 0]
    if not gpu_pods:
        return
    if num_cards == 1:
        terms = [instance.pods[p].gpu_milli * state.x_vars[(p, node_idx)] for p in gpu_pods]
        state.port.add(sum(terms) <= card_caps[0])
        return
    _add_multi_card_symmetry_broken(state, instance, node_idx, gpu_pods, card_caps)


def _add_multi_card_symmetry_broken(
    state: _ModelState,
    instance: ClusterInstance,
    node_idx: int,
    gpu_pods: list[int],
    card_caps: list[int],
) -> None:
    whole_pods = [p for p in gpu_pods if instance.pods[p].gpu_milli == MILLI_PER_GPU]
    frac_pods = [p for p in gpu_pods if instance.pods[p].gpu_milli < MILLI_PER_GPU]
    full_free = [d for d, cap in enumerate(card_caps) if cap == MILLI_PER_GPU]
    whole_terms = [instance.pods[p].gpu_devices * state.x_vars[(p, node_idx)] for p in whole_pods]
    if not frac_pods:
        if whole_terms:
            state.port.add(sum(whole_terms) <= len(full_free))
        return
    loads = _add_fractional_card_vars(state, instance, node_idx, frac_pods, card_caps)
    if whole_terms:
        _link_whole_and_fractional_cards(state, node_idx, full_free, card_caps, loads, whole_terms)


def _add_fractional_card_vars(
    state: _ModelState,
    instance: ClusterInstance,
    node_idx: int,
    frac_pods: list[int],
    card_caps: list[int],
) -> list[VarLike]:
    num_cards = len(card_caps)
    card_terms: list[list[object]] = [[] for _ in range(num_cards)]
    for p in frac_pods:
        pod = instance.pods[p]
        if pod.gpu_devices == num_cards:
            state.full_gpu_terms.setdefault(node_idx, []).append((pod.gpu_milli, state.x_vars[(p, node_idx)]))
            for d in range(num_cards):
                card_terms[d].append(pod.gpu_milli * state.x_vars[(p, node_idx)])
            continue
        dev_vars = [state.port.new_bool_var(f"dev_{p}_{node_idx}_{d}") for d in range(num_cards)]
        state.port.add(sum(dev_vars) == pod.gpu_devices * state.x_vars[(p, node_idx)])
        for d, dv in enumerate(dev_vars):
            state.partial_dev_vars[(p, node_idx, d)] = dv
            card_terms[d].append(pod.gpu_milli * dv)
    return _constrain_card_loads(state, node_idx, card_caps, card_terms)


def _constrain_card_loads(
    state: _ModelState,
    node_idx: int,
    card_caps: list[int],
    card_terms: list[list[object]],
) -> list[VarLike]:
    loads: list[VarLike] = []
    for d, cap in enumerate(card_caps):
        load_var = state.port.new_int_var(0, cap, f"cl_{node_idx}_{d}")
        state.port.add(load_var == sum(card_terms[d]))  # type: ignore[arg-type]
        state.card_load_vars[(node_idx, d)] = load_var
        loads.append(load_var)
    # Break identical-card permutation symmetry by ordering loads non-increasingly.
    for d in range(len(card_caps) - 1):
        if card_caps[d] == card_caps[d + 1]:
            state.port.add(loads[d] >= loads[d + 1])
    return loads


def _link_whole_and_fractional_cards(
    state: _ModelState,
    node_idx: int,
    full_free: list[int],
    card_caps: list[int],
    loads: list[VarLike],
    whole_terms: list[object],
) -> None:
    has_frac: list[VarLike] = []
    for pos, d in enumerate(full_free):
        flag = state.port.new_bool_var(f"hf_{node_idx}_{d}")
        state.port.add(loads[d] <= MILLI_PER_GPU * flag)
        if pos > 0 and full_free[pos - 1] == d - 1 and card_caps[d - 1] == card_caps[d]:
            state.port.add(has_frac[-1] >= flag)
        has_frac.append(flag)
    state.port.add(sum(whole_terms) + sum(has_frac) <= len(full_free))  # type: ignore[arg-type]


def _extract_result(
    instance: ClusterInstance,
    state: _ModelState,
    outcome: SolverOutcome,
    value_of: Callable[[VarLike], int],
    build_seconds: float,
    target_pods: tuple[int, ...],
    card_capacities: Mapping[int, list[int]] | None,
) -> MonolithicResult:
    assignment: dict[int, int] = {}
    card_loads: dict[int, list[int]] = {}
    if outcome.feasible:
        assignment = {p: n for (p, n), var in state.x_vars.items() if value_of(var) == 1}
        card_loads = _extract_card_loads(instance, state, assignment, value_of, card_capacities, state.node_pods)
    placed_gpu = round(sum(instance.pods[p].requests.gpu for p in assignment), 4)
    active_count = len(set(assignment.values()))
    return MonolithicResult(
        assignment=assignment,
        card_loads=card_loads,
        outcome=outcome,
        build_seconds=build_seconds,
        num_vars=state.port.num_vars,
        num_constraints=state.port.num_constraints,
        placed_pods=len(assignment),
        unplaced_pods=len(target_pods) - len(assignment),
        active_nodes=active_count,
        placed_gpu=placed_gpu,
        total_gpu_capacity=instance.total_gpu_capacity(),
    )


def _extract_card_loads(
    instance: ClusterInstance,
    state: _ModelState,
    assignment: Mapping[int, int],
    value_of: Callable[[VarLike], int],
    card_capacities: Mapping[int, list[int]] | None,
    target_nodes: Mapping[int, list[int]],
) -> dict[int, list[int]]:
    loads: dict[int, list[int]] = {}
    for n in target_nodes:
        node = instance.nodes[n]
        if node.gpu_devices is None:
            continue
        if node.gpu_devices == 1:
            used = sum(instance.pods[p].gpu_milli for p, a in assignment.items() if a == n and instance.pods[p].gpu_devices > 0)
            loads[n] = [used]
            continue
        orig_caps = list(card_capacities[n]) if card_capacities and n in card_capacities else [MILLI_PER_GPU] * node.gpu_devices
        node_loads = _fill_whole_card_slots(instance, state, assignment, value_of, n, node.gpu_devices, orig_caps)
        loads[n] = node_loads
    return loads


def _fill_whole_card_slots(
    instance: ClusterInstance,
    state: _ModelState,
    assignment: Mapping[int, int],
    value_of: Callable[[VarLike], int],
    node_idx: int,
    num_cards: int,
    orig_caps: list[int],
) -> list[int]:
    node_loads = (
        [value_of(state.card_load_vars[(node_idx, d)]) for d in range(num_cards)]
        if (node_idx, 0) in state.card_load_vars
        else [0] * num_cards
    )
    used_whole = sum(
        instance.pods[p].gpu_devices
        for p, a in assignment.items()
        if a == node_idx and instance.pods[p].gpu_devices > 0 and instance.pods[p].gpu_milli == MILLI_PER_GPU
    )
    for d in range(num_cards):
        if used_whole > 0 and node_loads[d] == 0 and orig_caps[d] == MILLI_PER_GPU:
            node_loads[d] = MILLI_PER_GPU
            used_whole -= 1
    return node_loads


def _empty_result(instance: ClusterInstance, _config: SolveConfig) -> MonolithicResult:
    outcome = SolverOutcome("OPTIMAL", True, True, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, process_peak_rss_mb(), [])
    return MonolithicResult({}, {}, outcome, 0.0, 0, 0, 0, 0, 0, 0.0, instance.total_gpu_capacity())


def _infeasible_result(
    instance: ClusterInstance, build_seconds: float, num_vars: int, num_constraints: int
) -> MonolithicResult:
    outcome = SolverOutcome(
        "INFEASIBLE", False, False, None, None, None, 0.0, 0, 0, 0, process_peak_rss_mb(), []
    )
    return MonolithicResult(
        {}, {}, outcome, build_seconds, num_vars, num_constraints, 0, len(instance.pods), 0, 0.0, instance.total_gpu_capacity()
    )
