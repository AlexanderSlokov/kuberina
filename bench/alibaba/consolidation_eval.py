"""Build manifest-clean consolidation prefixes and score online baselines (backlog X-14).

Experiment 1 compares Kuberina against FGD, Best-Fit, and Random at 60%, 70%, 80%, and
90% arrived GPU demand, where 100% of Pods fit (`unplaced = 0`). Declarations omit
`arrival` so Kuberina plans pure pre-deployment manifests.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import subprocess
import sys
import time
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
    """Return contiguous arrival rows up to `load_percent`% of `capacity_milli`.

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
        if running > limit:
            break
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
    by_node, placed_milli = _group_assigned_pods(prefix_rows, assignment, trace_pods)
    placed_count = sum(len(pods) for pods in by_node.values())
    stranded = sum(
        _stranded_milli_on_node(node_gpus[node], pods) for node, pods in by_node.items()
    )
    return ConsolidationOutcome(
        pods_offered=len(prefix_rows),
        pods_placed=placed_count,
        pods_rejected=len(prefix_rows) - placed_count,
        active_nodes=len(by_node),
        gpu_placed=round(placed_milli / MILLI_PER_DEVICE, 2),
        stranded_gpu=round(stranded / MILLI_PER_DEVICE, 2),
    )


def _group_assigned_pods(
    prefix_rows: Sequence[Mapping[str, str]],
    assignment: Mapping[str, str],
    trace_pods: Mapping[str, TracePod],
) -> tuple[dict[str, list[TracePod]], int]:
    by_node: dict[str, list[TracePod]] = {}
    placed_milli = 0
    for row in prefix_rows:
        node = assignment.get(row["pod"], "")
        if not node:
            continue
        pod = trace_pods[row["source_pod"]]
        by_node.setdefault(node, []).append(pod)
        placed_milli += pod.gpu_milli_total
    return by_node, placed_milli


def _stranded_milli_on_node(device_count: int, pods: Sequence[TracePod]) -> int:
    shares = sorted(
        [
            (min(pod.gpu_milli, MILLI_PER_DEVICE), pod.num_gpu)
            for pod in pods
            if pod.num_gpu > 0
        ],
        reverse=True,
    )
    free = [MILLI_PER_DEVICE] * device_count
    for milli, count in shares:
        candidates = sorted(
            (i for i, rem in enumerate(free) if rem >= milli), key=lambda i: (free[i], i)
        )
        for dev_idx in candidates[:count]:
            free[dev_idx] -= milli
    return sum(rem for rem in free if 0 < rem < MILLI_PER_DEVICE)


def write_prefix_workload_file(
    infra_path: Path,
    sequence_path: Path,
    pods_csv: Path,
    load_percent: int,
    out_workloads: Path,
) -> tuple[list[dict[str, str]], dict[str, TracePod], dict[str, int]]:
    """Write `out_workloads` for `load_percent`% and return rows, pods, and node GPUs.

    Example:
        prefix, pods, gpus = write_prefix_workload_file(infra, seq, csv_path, 80, out)
    """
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
    """Return serialized outcomes for every policy column and every blueprint.

    Example:
        summary = outcomes_for_prefix(rows, trace_pods, node_gpus, {"phase1": bp_path})
    """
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


def assert_clean_inspection(inspector_stdout: str, require_all_assigned: bool) -> None:
    """Raise `RuntimeError` if `inspector.py` reported any constraint or placement problem.

    Example:
        >>> assert_clean_inspection(
        ...     "Selector Violations: 0\\nCapacity Overflow (CPU): 0.00\\nGPU Device Violations: 0\\n"
        ...     "Unassigned Pods: 0\\nAffinity Violations: 0\\nPlacement Problems: 0\\n", True)
    """
    required = [
        "Selector Violations: 0",
        "GPU Device Violations: 0",
        "Affinity Violations: 0",
        "Placement Problems: 0",
    ]
    if require_all_assigned:
        required.append("Unassigned Pods: 0")
    missing = [marker for marker in required if marker not in inspector_stdout]
    bad_cap = [
        ln for ln in inspector_stdout.splitlines()
        if ln.startswith("Capacity Overflow") and not ln.endswith(": 0.00")
    ]
    if missing or bad_cap:
        raise RuntimeError(
            f"inspector reported violations: missing={missing!r}, overflows={bad_cap!r}; "
            "expected all zero"
        )


def _solve_and_inspect(
    solver: Path,
    inspector: Path,
    infra: Path,
    workloads: Path,
    run_dir: Path,
    extra_flags: Sequence[str],
) -> tuple[Path, float]:
    run_dir.mkdir(parents=True, exist_ok=True)
    solution = run_dir / "blueprint.yaml"
    cmd = [
        str(solver),
        "--infra",
        str(infra),
        "--workloads",
        str(workloads),
        "--out",
        str(solution),
        *extra_flags,
    ]
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=run_dir, capture_output=True, text=True, check=True)
    wall = round(time.perf_counter() - t0, 3)
    (run_dir / "console.txt").write_text(res.stdout, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(res.stderr, encoding="utf-8")
    _run_inspector_check(inspector, infra, workloads, solution, run_dir)
    return solution, wall


def _run_inspector_check(
    inspector: Path, infra: Path, workloads: Path, solution: Path, run_dir: Path
) -> None:
    cmd = [
        sys.executable, str(inspector), "--infra", str(infra),
        "--workloads", str(workloads), "--solution", str(solution),
        "--output", str(run_dir / "dashboard.html"),
    ]
    insp = subprocess.run(cmd, capture_output=True, text=True, check=True)
    (run_dir / "inspector.txt").write_text(insp.stdout, encoding="utf-8")
    (run_dir / "dashboard.html").unlink(missing_ok=True)
    assert_clean_inspection(insp.stdout, require_all_assigned=True)


def _compress_and_remove(path: Path) -> None:
    gz_path = path.with_suffix(path.suffix + ".gz")
    with path.open("rb") as src, gzip.open(gz_path, "wb") as dst:
        dst.write(src.read())
    path.unlink()


def _run_load_cell(args: argparse.Namespace, load: int) -> dict[str, object]:
    cell_dir = args.out / f"load{load:02d}"
    workloads = cell_dir / "workloads.yaml"
    cell_dir.mkdir(parents=True, exist_ok=True)
    prefix, pods, gpus = write_prefix_workload_file(
        args.infra, args.sequence, args.pods, load, workloads
    )
    bps, walls = _solve_cell_configs(args, workloads, cell_dir)
    outcomes = outcomes_for_prefix(prefix, pods, gpus, bps)
    for bp in bps.values():
        _compress_and_remove(bp)
    workloads.unlink()
    return {"load_percent": load, "wall_seconds": walls, "outcomes": outcomes}


def _solve_cell_configs(
    args: argparse.Namespace, workloads: Path, cell_dir: Path
) -> tuple[dict[str, Path], dict[str, float]]:
    sol_p1, wall_p1 = _solve_and_inspect(
        args.solver, args.inspector, args.infra, workloads, cell_dir / "phase1", ("--no-ga",)
    )
    bps: dict[str, Path] = {"kuberina_phase1": sol_p1}
    walls: dict[str, float] = {"kuberina_phase1": wall_p1}
    if args.with_ga:
        sol_ga, wall_ga = _solve_and_inspect(
            args.solver, args.inspector, args.infra, workloads, cell_dir / "phase1+ga", ()
        )
        bps["kuberina_phase1_ga"] = sol_ga
        walls["kuberina_phase1_ga"] = wall_ga
    return bps, walls


def main(argv: Sequence[str] | None = None) -> int:
    """Run consolidation cells across `--loads` for one seed and write `summary.json`.

    Example:
        python -m alibaba.consolidation_eval --infra ... --sequence ... --pods ... --out ...
    """
    args = _parse_args(argv)
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    args.infra = args.infra.resolve()
    args.solver = args.solver.resolve()
    args.inspector = args.inspector.resolve()
    loads = [int(part) for part in args.loads.split(",")]
    cells = [_run_load_cell(args, load) for load in loads]
    payload = {"seed_dir": args.sequence.parent.name, "cells": cells}
    (args.out / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload))
    return 0


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--infra", type=Path, required=True)
    parser.add_argument("--sequence", type=Path, required=True)
    parser.add_argument("--pods", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--inspector", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--loads", default="60,70,80,90")
    parser.add_argument("--with-ga", action="store_true")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
