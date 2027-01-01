"""Equal-budget comparison harness for Kuberina and OR-Tools CP-SAT baselines."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from alibaba.yaml_io import read_yaml_document
from cpsat.blueprint_io import run_kuberina_check
from cpsat.ir_model import ClusterInstance
from cpsat.ir_parse import load_cluster_instance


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
    code, wall, peak_rss_mb = _run_command_with_rss(cmd, run_dir / "stdout.txt", run_dir / "stderr.txt")
    if code != 0:
        raise RuntimeError(f"mode {mode!r} exited {code}; inspect {run_dir / 'stderr.txt'}")
    _maybe_verify(req, bp_path)
    return _summarize_kuberina_bp(mode, bp_path, instance, wall, peak_rss_mb)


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
    mode: str, bp_path: Path, instance: ClusterInstance, wall: float, peak_rss_mb: float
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
        "peak_rss_mb": peak_rss_mb,
        "mip_gap_pct": None,
    }


def _run_cpsat_mode(
    req: CompareRequest, instance: ClusterInstance, mode: str, budget: float
) -> dict[str, object]:
    if mode not in ("cpsat_monolithic", "cpsat_monolithic_warm", "cpsat_pop"):
        raise ValueError(
            f"unknown compare mode {mode!r}; expected kuberina_phase1, kuberina_ga, "
            "cpsat_monolithic, cpsat_monolithic_warm, or cpsat_pop"
        )
    run_dir = req.out_dir / f"{mode}_{int(budget)}s"
    run_dir.mkdir(parents=True, exist_ok=True)
    bp_path = run_dir / "blueprint.yaml"
    metrics_path = run_dir / "metrics.json"
    cmd = _build_cpsat_cmd(req, mode, budget, bp_path, metrics_path)
    cwd = Path(__file__).resolve().parents[1]
    code, wall, child_rss = _run_command_with_rss(cmd, run_dir / "stdout.txt", run_dir / "stderr.txt", cwd=cwd)
    if not metrics_path.exists():
        return _failed_cpsat_row(mode, budget, code, len(instance.pods), wall, child_rss)
    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    if bool(payload.get("feasible")):
        _maybe_verify(req, bp_path)
    return _format_cpsat_row(mode, budget, payload, child_rss)


def _failed_cpsat_row(
    mode: str, budget: float, code: int, total_pods: int, wall: float, peak_rss_mb: float
) -> dict[str, object]:
    status = "OOM_KILLED" if code in (-9, 137) else f"FAILED_EXIT_{code}"
    return {
        "mode": mode, "budget_s": budget, "status": status,
        "placed_pods": 0, "unplaced_pods": total_pods,
        "active_nodes": 0, "placed_gpu": 0.0,
        "wall_seconds": wall, "peak_rss_mb": peak_rss_mb, "mip_gap_pct": None,
    }


def _build_cpsat_cmd(
    req: CompareRequest, mode: str, budget: float, bp_path: Path, metrics_path: Path
) -> list[str]:
    solver_mode = "pop" if mode == "cpsat_pop" else "monolithic"
    cmd = [
        sys.executable, "-m", "cpsat.cli", "solve",
        "--infra", str(req.infra), "--workloads", str(req.workloads), "--out", str(bp_path),
        "--mode", solver_mode, "--time-limit", str(budget), "--threads", str(req.threads),
        "--partitions", str(req.partitions), "--partition-strategy", req.partition_strategy,
        "--pack-memory-by", req.pack_memory_by, "--seed", str(req.seed),
        "--metrics-out", str(metrics_path),
    ]
    if mode == "cpsat_monolithic_warm":
        hint_path = req.out_dir / "kuberina_phase1" / "blueprint.yaml"
        if not hint_path.exists():
            raise ValueError(
                f"mode 'cpsat_monolithic_warm' requires kuberina_phase1 blueprint at {hint_path}"
            )
        cmd.extend(["--hint-blueprint", str(hint_path)])
    if req.admission is not None:
        cmd.extend(["--admission", req.admission])
    if req.headroom is not None:
        cmd.extend(["--headroom", str(req.headroom)])
    return cmd


def _format_cpsat_row(
    mode: str, budget: float, payload: Mapping[str, object], child_rss: float
) -> dict[str, object]:
    if mode in ("cpsat_monolithic", "cpsat_monolithic_warm"):
        out = payload["outcome"]
        peak = max(float(out.get("peak_rss_mb", 0.0)), child_rss)  # type: ignore[union-attr]
        return {
            "mode": mode, "budget_s": budget, "status": out["status"],  # type: ignore[index]
            "placed_pods": payload["placed_pods"], "unplaced_pods": payload["unplaced_pods"],
            "active_nodes": payload["active_nodes"], "placed_gpu": payload["placed_gpu"],
            "wall_seconds": out["wall_seconds"], "peak_rss_mb": round(peak, 2),  # type: ignore[index]
            "mip_gap_pct": out["mip_gap_pct"],  # type: ignore[index]
            "num_vars": payload["num_vars"], "num_constraints": payload["num_constraints"],
        }
    peak = max(float(payload.get("peak_rss_mb", 0.0)), child_rss)  # type: ignore[arg-type]
    return {
        "mode": mode, "budget_s": budget, "status": payload["status"],
        "placed_pods": payload["placed_pods"], "unplaced_pods": payload["unplaced_pods"],
        "active_nodes": payload["active_nodes"], "placed_gpu": payload["placed_gpu"],
        "wall_seconds": payload["wall_seconds"], "peak_rss_mb": round(peak, 2),
        "mip_gap_pct": None,
    }


def _run_command_with_rss(
    cmd: list[str], stdout_path: Path, stderr_path: Path, cwd: Path | None = None
) -> tuple[int, float, float]:
    # Prefer /usr/bin/time on Linux so peak RSS excludes the forked Python parent footprint.
    time_bin = Path("/usr/bin/time")
    if sys.platform != "win32" and time_bin.is_file():
        return _run_with_gnu_time(time_bin, cmd, stdout_path, stderr_path, cwd)
    t0 = time.perf_counter()
    with stdout_path.open("w", encoding="utf-8") as out_f, stderr_path.open("w", encoding="utf-8") as err_f:
        proc = subprocess.Popen(cmd, stdout=out_f, stderr=err_f, cwd=cwd)
        if sys.platform != "win32":
            _pid, wait_status, rusage = os.wait4(proc.pid, 0)
            divisor = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
            code = os.waitstatus_to_exitcode(wait_status)
            return code, round(time.perf_counter() - t0, 4), round(rusage.ru_maxrss / divisor, 2)
        code = proc.wait()
        rss = _windows_child_peak_rss_mb(int(getattr(proc, "_handle", 0)))
        return code, round(time.perf_counter() - t0, 4), rss


def _run_with_gnu_time(
    time_bin: Path, cmd: list[str], stdout_path: Path, stderr_path: Path, cwd: Path | None
) -> tuple[int, float, float]:
    rss_path = stdout_path.with_suffix(".rss")
    wrapped = [str(time_bin), "-f", "%M", "-o", str(rss_path), *cmd]
    t0 = time.perf_counter()
    with stdout_path.open("w", encoding="utf-8") as out_f, stderr_path.open("w", encoding="utf-8") as err_f:
        code = subprocess.run(wrapped, stdout=out_f, stderr=err_f, cwd=cwd, check=False).returncode
    wall = round(time.perf_counter() - t0, 4)
    rss_mb = _parse_rss_kb_file(rss_path)
    return code, wall, rss_mb


def _parse_rss_kb_file(rss_path: Path) -> float:
    if not rss_path.exists():
        return 0.0
    text = rss_path.read_text(encoding="utf-8").strip()
    rss_path.unlink(missing_ok=True)
    try:
        return round(float(text.splitlines()[-1]) / 1024.0, 2)
    except (IndexError, ValueError):
        return 0.0


def _windows_child_peak_rss_mb(handle: int) -> float:
    if handle == 0:
        return 0.0
    class _Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ]
    counters = _Counters()
    counters.cb = ctypes.sizeof(counters)
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb) == 0:
        return 0.0
    return round(counters.PeakWorkingSetSize / (1024.0 * 1024.0), 2)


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
