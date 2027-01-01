"""Equal-budget comparison harness for Kuberina and OR-Tools CP-SAT baselines."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from alibaba.yaml_io import read_yaml_document
from cpsat.blueprint_io import build_blueprint_document, run_kuberina_check, write_blueprint
from cpsat.ir_model import ClusterInstance
from cpsat.ir_parse import load_cluster_instance
from cpsat.monolithic import SolveConfig, solve_monolithic
from cpsat.pop_solver import PopConfig, solve_pop


@dataclass(frozen=True)
class CompareRequest:
    """Parameters for one time-budgeted multi-solver comparison sweep."""

    infra: Path
    workloads: Path
    out_dir: Path
    solver: Path | None
    kuberina: Path | None
    budgets: tuple[float, ...]
    threads: int
    partitions: int
    partition_strategy: str
    admission: str | None
    headroom: float | None
    pack_memory_by: str
    modes: tuple[str, ...]
    seed: int


def run_comparison(req: CompareRequest) -> dict[str, object]:
    """Execute all requested solver modes and budgets, writing `blueprint.yaml` checks.

    Example:
        summary = run_comparison(req)
    """
    req.out_dir.mkdir(parents=True, exist_ok=True)
    instance = load_cluster_instance(req.infra, req.workloads, req.headroom, req.pack_memory_by)
    rows: list[dict[str, object]] = []
    for mode in req.modes:
        if mode in ("kuberina_phase1", "kuberina_ga"):
            rows.append(_run_kuberina_mode(req, instance, mode))
            continue
        for budget in req.budgets:
            rows.append(_run_cpsat_mode(req, instance, mode, budget))
    return {
        "nodes": len(instance.nodes),
        "pods": len(instance.pods),
        "groups": len(instance.groups),
        "threads": req.threads,
        "admission": req.admission,
        "headroom": req.headroom,
        "pack_memory_by": req.pack_memory_by,
        "rows": rows,
    }


def render_markdown_summary(payload: Mapping[str, object]) -> str:
    """Format a comparison JSON payload as a concise Markdown table.

    Example:
        text = render_markdown_summary({"rows": []})
    """
    lines = [
        "| Mode | Budget (s) | Status | Placed | Unplaced | Active nodes | GPU placed | Wall (s) | Peak RSS (MiB) | Gap (%) |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in payload.get("rows", ()):  # type: ignore[union-attr]
        gap = "-" if row.get("mip_gap_pct") is None else f"{row['mip_gap_pct']}"
        lines.append(
            f"| {row['mode']} | {row['budget_s']} | {row['status']} | {row['placed_pods']} | "
            f"{row['unplaced_pods']} | {row['active_nodes']} | {row['placed_gpu']} | "
            f"{row['wall_seconds']} | {row['peak_rss_mb']} | {gap} |"
        )
    return "\n".join(lines) + "\n"


def _run_kuberina_mode(
    req: CompareRequest, instance: ClusterInstance, mode: str
) -> dict[str, object]:
    if req.solver is None:
        raise ValueError(f"mode {mode!r} requires --solver pointing to kuberina-engine")
    run_dir = req.out_dir / mode
    run_dir.mkdir(parents=True, exist_ok=True)
    bp_path = run_dir / "blueprint.yaml"
    cmd = _build_kuberina_cmd(req, mode, bp_path)
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    wall = round(time.perf_counter() - t0, 4)
    (run_dir / "stdout.txt").write_text(proc.stdout, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(proc.stderr, encoding="utf-8")
    _maybe_verify(req, bp_path)
    return _summarize_kuberina_bp(mode, bp_path, instance, wall)


def _build_kuberina_cmd(req: CompareRequest, mode: str, bp_path: Path) -> list[str]:
    cmd = [
        str(req.solver),
        "--infra",
        str(req.infra),
        "--workloads",
        str(req.workloads),
        "--out",
        str(bp_path),
        "--no-color",
    ]
    if req.headroom is not None:
        cmd.extend(["--headroom", str(req.headroom)])
    if req.admission is not None:
        cmd.extend(["--admission", req.admission])
    if req.pack_memory_by != "request":
        cmd.extend(["--pack-memory-by", req.pack_memory_by])
    if mode == "kuberina_phase1":
        cmd.append("--no-ga")
    return cmd


def _summarize_kuberina_bp(
    mode: str, bp_path: Path, instance: ClusterInstance, wall: float
) -> dict[str, object]:
    bp = read_yaml_document(bp_path)
    meta = bp.get("metadata") or {}
    sol = bp.get("solution") or {}
    unp = bp.get("unplaced") or []
    gpu_by_id = {p.identity: p.requests.gpu for p in instance.pods}
    placed_gpu = round(sum(gpu_by_id.get(str(pid), 0.0) for pid in sol), 4)  # type: ignore[union-attr]
    return {
        "mode": mode,
        "budget_s": "-",
        "status": "FEASIBLE" if meta.get("feasible") else "INFEASIBLE",  # type: ignore[union-attr]
        "placed_pods": len(sol),  # type: ignore[arg-type]
        "unplaced_pods": len(unp),  # type: ignore[arg-type]
        "active_nodes": int(meta.get("activeNodes", 0)),  # type: ignore[union-attr]
        "placed_gpu": placed_gpu,
        "wall_seconds": wall,
        "peak_rss_mb": 0.0,
        "mip_gap_pct": None,
    }


def _run_cpsat_mode(
    req: CompareRequest, instance: ClusterInstance, mode: str, budget: float
) -> dict[str, object]:
    run_dir = req.out_dir / f"{mode}_{int(budget)}s"
    bp_path = run_dir / "blueprint.yaml"
    if mode == "cpsat_monolithic":
        res = solve_monolithic(
            instance,
            SolveConfig(budget, req.threads, req.seed, req.admission),
        )
        doc = build_blueprint_document(instance, res.assignment, res.outcome.feasible, req.admission)
        write_blueprint(doc, bp_path, f"Generated by bench/cpsat monolithic ({budget}s).")
        _maybe_verify(req, bp_path)
        return _mono_row(mode, budget, res)
    if mode == "cpsat_pop":
        pop_res = solve_pop(
            instance,
            PopConfig(req.partitions, budget, req.threads, req.seed, req.admission, partition_strategy=req.partition_strategy),
        )
        doc = build_blueprint_document(instance, pop_res.assignment, pop_res.feasible, req.admission)
        write_blueprint(doc, bp_path, f"Generated by bench/cpsat pop k={req.partitions} ({budget}s).")
        _maybe_verify(req, bp_path)
        return _pop_row(mode, budget, pop_res)
    raise ValueError(f"unknown compare mode {mode!r}; expected kuberina_phase1, kuberina_ga, cpsat_monolithic, or cpsat_pop")


def _mono_row(mode: str, budget: float, res: object) -> dict[str, object]:
    out = res.outcome  # type: ignore[attr-defined]
    return {
        "mode": mode,
        "budget_s": budget,
        "status": out.status,
        "placed_pods": res.placed_pods,  # type: ignore[attr-defined]
        "unplaced_pods": res.unplaced_pods,  # type: ignore[attr-defined]
        "active_nodes": res.active_nodes,  # type: ignore[attr-defined]
        "placed_gpu": res.placed_gpu,  # type: ignore[attr-defined]
        "wall_seconds": out.wall_seconds,
        "peak_rss_mb": out.peak_rss_mb,
        "mip_gap_pct": out.mip_gap_pct,
        "num_vars": res.num_vars,  # type: ignore[attr-defined]
        "num_constraints": res.num_constraints,  # type: ignore[attr-defined]
    }


def _pop_row(mode: str, budget: float, res: object) -> dict[str, object]:
    return {
        "mode": mode,
        "budget_s": budget,
        "status": "FEASIBLE" if res.feasible else "INFEASIBLE",  # type: ignore[attr-defined]
        "placed_pods": res.placed_pods,  # type: ignore[attr-defined]
        "unplaced_pods": res.unplaced_pods,  # type: ignore[attr-defined]
        "active_nodes": res.active_nodes,  # type: ignore[attr-defined]
        "placed_gpu": res.placed_gpu,  # type: ignore[attr-defined]
        "wall_seconds": res.wall_seconds,  # type: ignore[attr-defined]
        "peak_rss_mb": res.peak_rss_mb,  # type: ignore[attr-defined]
        "mip_gap_pct": None,
    }


def _maybe_verify(req: CompareRequest, bp_path: Path) -> None:
    if req.kuberina is None:
        return
    run_kuberina_check(
        req.kuberina,
        req.infra,
        req.workloads,
        bp_path,
        pack_memory_by=req.pack_memory_by,
        require_all_assigned=req.admission is None,
    )


def parse_csv_floats(raw: str) -> tuple[float, ...]:
    """Parse a comma-separated list of positive numbers.

    Example:
        >>> parse_csv_floats("1, 30, 300")
        (1.0, 30.0, 300.0)
    """
    return tuple(float(item.strip()) for item in raw.split(",") if item.strip())


def parse_csv_strings(raw: Sequence[str] | str) -> tuple[str, ...]:
    """Parse a comma-separated list of non-empty mode names.

    Example:
        >>> parse_csv_strings("a, b")
        ('a', 'b')
    """
    text = raw if isinstance(raw, str) else ",".join(raw)
    return tuple(item.strip() for item in text.split(",") if item.strip())
