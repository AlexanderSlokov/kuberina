"""Offline Baseline 2: POP + CP-SAT (Partitioned Optimization Problems, SOSP '21).

Divides nodes and Pods (keeping Pod groups intact) into `k` balanced sub-problems,
solves them in parallel with `solve_monolithic`, computes exact remaining per-node
and per-card capacities, and runs a global residual pass over unplaced Pods.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from cpsat.ir_model import CapacityVec, ClusterInstance, PodGroupSpec
from cpsat.monolithic import MonolithicResult, SolveConfig, solve_monolithic
from cpsat.quantity import MILLI_PER_GPU
from cpsat.solver_port import process_peak_rss_mb


@dataclass(frozen=True)
class PopConfig:
    """Parameters controlling a partitioned POP + CP-SAT solve."""

    partitions: int = 16
    time_limit_s: float = 30.0
    num_workers: int = 8
    random_seed: int = 42
    admission: str | None = None
    residual_time_fraction: float = 0.25
    partition_strategy: str = "random"
    include_soft_affinity: bool = True
    include_soft_spread: bool = True
    max_residual_pairs: int = 250_000
    min_sub_workers: int = 2


@dataclass(frozen=True)
class PopResult:
    """Merged placement and telemetry from POP + CP-SAT."""

    assignment: dict[int, int]
    subproblem_outcomes: list[dict[str, object]]
    residual_outcome: dict[str, object] | None
    wall_seconds: float
    peak_rss_mb: float
    placed_pods: int
    unplaced_pods: int
    active_nodes: int
    placed_gpu: float
    total_gpu_capacity: float
    status: str
    feasible: bool


def partition_cluster(
    instance: ClusterInstance, partitions: int, seed: int, strategy: str = "random"
) -> tuple[list[tuple[tuple[int, ...], tuple[int, ...]]], list[int]]:
    """Split nodes and Pods into `k` partitions, returning `(partitions, deferred_pods)`.

    Members of one `PodGroupSpec` stay together in a single partition. Groups that
    cannot fit inside any single partition's node slice are deferred to the residual pass.

    Example:
        parts, deferred = partition_cluster(instance, partitions=4, seed=42)
    """
    if strategy not in ("random", "stratified"):
        raise ValueError(f"partition strategy {strategy!r} is invalid; expected 'random' or 'stratified'")
    k = min(max(1, partitions), max(1, len(instance.nodes)))
    rng = random.Random(seed)
    node_buckets = _partition_nodes(instance, k, rng, strategy)
    pod_buckets, deferred = _partition_pods(instance, node_buckets, k, rng)
    pairs = [(tuple(sorted(node_buckets[i])), tuple(sorted(pod_buckets[i]))) for i in range(k)]
    return pairs, sorted(deferred)


def solve_pop(instance: ClusterInstance, config: PopConfig) -> PopResult:
    """Run parallel partitioned CP-SAT followed by a global residual pass.

    Example:
        result = solve_pop(instance, PopConfig(partitions=4, time_limit_s=10.0, num_workers=4))
    """
    t0 = time.perf_counter()
    parts, deferred = partition_cluster(instance, config.partitions, config.random_seed, config.partition_strategy)
    sub_results = _run_subproblems(instance, parts, config)
    assignment, card_loads = _merge_subresults(sub_results)
    unplaced = _collect_unplaced(instance, assignment, deferred)
    rem_budget = max(0.25, config.time_limit_s - (time.perf_counter() - t0))
    residual_summary = _run_residual_if_needed(instance, unplaced, assignment, card_loads, config, rem_budget)
    wall = round(time.perf_counter() - t0, 4)
    return _build_pop_result(instance, assignment, sub_results, residual_summary, wall, config.admission)


def _partition_nodes(
    instance: ClusterInstance, k: int, rng: random.Random, strategy: str
) -> list[list[int]]:
    buckets: list[list[int]] = [[] for _ in range(k)]
    indices = list(range(len(instance.nodes)))
    if strategy == "random":
        rng.shuffle(indices)
        for pos, n in enumerate(indices):
            buckets[pos % k].append(n)
        return buckets
    by_stratum: dict[tuple[int | None, str], list[int]] = {}
    for n in indices:
        node = instance.nodes[n]
        key = (node.gpu_devices, node.labels.get("gpu-model", ""))
        by_stratum.setdefault(key, []).append(n)
    cursor = 0
    for key in sorted(by_stratum, key=str):
        group = by_stratum[key]
        rng.shuffle(group)
        for n in group:
            buckets[cursor % k].append(n)
            cursor += 1
    return buckets


def _partition_pods(
    instance: ClusterInstance,
    node_buckets: list[list[int]],
    k: int,
    rng: random.Random,
) -> tuple[list[list[int]], list[int]]:
    pod_buckets: list[list[int]] = [[] for _ in range(k)]
    grouped: set[int] = set()
    deferred: list[int] = []
    for group in instance.groups:
        grouped.update(group.pod_indices)
        _place_group_in_partition(instance, group, node_buckets, pod_buckets, deferred, rng)
    free_pods = [p for p in range(len(instance.pods)) if p not in grouped]
    rng.shuffle(free_pods)
    for pos, p in enumerate(free_pods):
        pod_buckets[pos % k].append(p)
    return pod_buckets, deferred


def _place_group_in_partition(
    instance: ClusterInstance,
    group: PodGroupSpec,
    node_buckets: list[list[int]],
    pod_buckets: list[list[int]],
    deferred: list[int],
    rng: random.Random,
) -> None:
    viable = [idx for idx, nodes in enumerate(node_buckets) if _partition_fits_group(instance, group, nodes)]
    if not viable:
        deferred.extend(group.pod_indices)
        return
    chosen = rng.choice(viable)
    pod_buckets[chosen].extend(group.pod_indices)


def _partition_fits_group(
    instance: ClusterInstance, group: PodGroupSpec, nodes: list[int]
) -> bool:
    if not nodes:
        return False
    subset = tuple(nodes)
    counts = [len(instance.eligible_nodes(p, subset)) for p in group.pod_indices]
    return sum(1 for c in counts if c > 0) >= group.min_members


def compute_subproblem_budget(num_active: int, config: PopConfig) -> tuple[int, int, float]:
    """Return `(max_parallel, sub_workers, sub_time_s)` sized for sequential executor waves.

    Keeps at least `min_sub_workers` threads per CP-SAT sub-problem when available so
    OR-Tools keeps its multi-threaded portfolio heuristics active.

    Example:
        >>> compute_subproblem_budget(16, PopConfig(partitions=16, time_limit_s=30.0, num_workers=8))
        (4, 2, 5.625)
    """
    total_threads = max(1, config.num_workers)
    # WHY min_sub_workers=2: CP-SAT with 1 worker disables portfolio primal heuristics
    # and stalls on fractional-GPU LP relaxations (0 Pods on Alibaba part-0 at 56 s).
    min_workers = min(max(1, config.min_sub_workers), total_threads)
    max_parallel = max(1, min(num_active, total_threads // min_workers))
    waves = math.ceil(num_active / max_parallel)
    sub_workers = max(1, total_threads // max_parallel)
    sub_budget = config.time_limit_s * (1.0 - config.residual_time_fraction)
    sub_time = max(0.1, sub_budget / waves)
    return max_parallel, sub_workers, sub_time


def _run_subproblems(
    instance: ClusterInstance,
    parts: list[tuple[tuple[int, ...], tuple[int, ...]]],
    config: PopConfig,
) -> list[MonolithicResult]:
    active_parts = [(idx, n_ids, p_ids) for idx, (n_ids, p_ids) in enumerate(parts) if n_ids and p_ids]
    if not active_parts:
        return []
    max_parallel, sub_workers, sub_time = compute_subproblem_budget(len(active_parts), config)

    def _solve_one(item: tuple[int, tuple[int, ...], tuple[int, ...]]) -> MonolithicResult:
        part_idx, n_ids, p_ids = item
        sub_cfg = SolveConfig(
            time_limit_s=sub_time,
            num_workers=sub_workers,
            random_seed=config.random_seed + part_idx,
            # Always use free admission inside a partition so tight splits spill to residual.
            admission="free",
            include_soft_affinity=config.include_soft_affinity,
            include_soft_spread=config.include_soft_spread,
        )
        return solve_monolithic(instance, sub_cfg, pod_subset=p_ids, node_subset=n_ids)

    with ThreadPoolExecutor(max_workers=max_parallel) as pool:
        return list(pool.map(_solve_one, active_parts))


def _merge_subresults(
    sub_results: list[MonolithicResult],
) -> tuple[dict[int, int], dict[int, list[int]]]:
    assignment: dict[int, int] = {}
    card_loads: dict[int, list[int]] = {}
    for res in sub_results:
        assignment.update(res.assignment)
        for n, loads in res.card_loads.items():
            card_loads[n] = list(loads)
    return assignment, card_loads


def _collect_unplaced(
    instance: ClusterInstance, assignment: Mapping[int, int], deferred: list[int]
) -> list[int]:
    unplaced = set(deferred)
    for p in range(len(instance.pods)):
        if p not in assignment:
            unplaced.add(p)
    return sorted(unplaced)


def _run_residual_if_needed(
    instance: ClusterInstance,
    unplaced: list[int],
    assignment: dict[int, int],
    card_loads: dict[int, list[int]],
    config: PopConfig,
    rem_budget: float,
) -> dict[str, object] | None:
    if not unplaced:
        return None
    if rem_budget <= 0.3 or len(unplaced) * len(instance.nodes) > config.max_residual_pairs:
        return {
            "label": "residual",
            "status": "SKIPPED_OVER_BUDGET",
            "feasible": False,
            "placed_pods": 0,
            "unplaced_pods": len(unplaced),
            "wall_seconds": 0.0,
            "build_seconds": 0.0,
            "mip_gap_pct": None,
        }
    rem_caps = _remaining_node_caps(instance, assignment)
    rem_cards = _remaining_card_caps(instance, card_loads)
    res_cfg = SolveConfig(
        time_limit_s=rem_budget,
        num_workers=config.num_workers,
        random_seed=config.random_seed + 1000,
        admission=config.admission,
        include_soft_affinity=config.include_soft_affinity,
        include_soft_spread=config.include_soft_spread,
    )
    res = solve_monolithic(
        instance,
        res_cfg,
        card_capacities=rem_cards,
        node_cap_override=rem_caps,
        pod_subset=tuple(unplaced),
        prior_assignment=assignment,
    )
    if res.outcome.feasible:
        assignment.update(res.assignment)
    return _summarize_subresult(res, label="residual")


def _remaining_node_caps(
    instance: ClusterInstance, assignment: Mapping[int, int]
) -> dict[int, CapacityVec]:
    caps: dict[int, CapacityVec] = {n: node.plan_capacity for n, node in enumerate(instance.nodes)}
    for p, n in assignment.items():
        caps[n] = caps[n].subtract(instance.pods[p].requests)
    return caps


def _remaining_card_caps(
    instance: ClusterInstance, card_loads: Mapping[int, list[int]]
) -> dict[int, list[int]]:
    rem: dict[int, list[int]] = {}
    for n, node in enumerate(instance.nodes):
        if node.gpu_devices is None:
            continue
        used = card_loads.get(n)
        if used is None:
            rem[n] = [MILLI_PER_GPU] * node.gpu_devices
            continue
        rem[n] = [max(0, MILLI_PER_GPU - u) for u in used]
    return rem


def _summarize_subresult(res: MonolithicResult, label: str) -> dict[str, object]:
    return {
        "label": label,
        "status": res.outcome.status,
        "feasible": res.outcome.feasible,
        "placed_pods": res.placed_pods,
        "unplaced_pods": res.unplaced_pods,
        "wall_seconds": res.outcome.wall_seconds,
        "build_seconds": res.build_seconds,
        "mip_gap_pct": res.outcome.mip_gap_pct,
    }


def _derive_pop_status(
    admission: str | None,
    placed_count: int,
    unplaced_count: int,
    sub_outcomes: list[dict[str, object]],
    residual_summary: dict[str, object] | None,
) -> tuple[str, bool]:
    all_summaries = [*sub_outcomes, *([residual_summary] if residual_summary is not None else [])]
    statuses = [str(s["status"]) for s in all_summaries]
    if admission == "free":
        if placed_count > 0 or (statuses and all(st in ("OPTIMAL", "FEASIBLE") for st in statuses)):
            return "FEASIBLE", True
        if any(st in ("UNKNOWN", "SKIPPED_OVER_BUDGET") for st in statuses):
            return "UNKNOWN", False
        return "INFEASIBLE", False
    if unplaced_count == 0 and (residual_summary is None or bool(residual_summary["feasible"])):
        return "FEASIBLE", True
    if any(st == "INFEASIBLE" for st in statuses):
        return "INFEASIBLE", False
    return "UNKNOWN", False


def _build_pop_result(
    instance: ClusterInstance,
    assignment: dict[int, int],
    sub_results: list[MonolithicResult],
    residual_summary: dict[str, object] | None,
    wall_seconds: float,
    admission: str | None,
) -> PopResult:
    unplaced_count = len(instance.pods) - len(assignment)
    sub_outcomes = [_summarize_subresult(r, f"part-{i}") for i, r in enumerate(sub_results)]
    status, feasible = _derive_pop_status(
        admission, len(assignment), unplaced_count, sub_outcomes, residual_summary
    )
    placed_gpu = round(sum(instance.pods[p].requests.gpu for p in assignment), 4)
    return PopResult(
        assignment=assignment,
        subproblem_outcomes=sub_outcomes,
        residual_outcome=residual_summary,
        wall_seconds=wall_seconds,
        peak_rss_mb=process_peak_rss_mb(),
        placed_pods=len(assignment),
        unplaced_pods=unplaced_count,
        active_nodes=len(set(assignment.values())),
        placed_gpu=placed_gpu,
        total_gpu_capacity=instance.total_gpu_capacity(),
        status=status,
        feasible=feasible,
    )
