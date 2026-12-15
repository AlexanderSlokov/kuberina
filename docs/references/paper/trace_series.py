"""Typed loaders for Alibaba GPU trace benchmark records used in Paper v2 figures."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import statistics


@dataclass(frozen=True)
class ConsolidationSnapshotSummary:
    """Mean active-server and stranded-GPU measurements across seeds 42 to 45."""

    loads_pct: tuple[int, ...]
    fgd_nodes_mean: tuple[float, ...]
    fgd_nodes_sd: tuple[float, ...]
    bestfit_nodes_mean: tuple[float, ...]
    random_nodes_mean: tuple[float, ...]
    kuberina_nodes_mean: tuple[float, ...]
    kuberina_nodes_sd: tuple[float, ...]
    fgd_stranded_gpu: tuple[float, ...]
    bestfit_stranded_gpu: tuple[float, ...]
    kuberina_stranded_gpu: tuple[float, ...]


@dataclass(frozen=True)
class SeedOverloadPoint:
    """Held-out test seed GPU allocation percentages at 130% demand, with start/end fitness."""

    seed_id: int
    fgd_pct: float
    phase1_pct: float
    phase1_ga_pct: float
    phase1_gpu_placed: float
    seed_fitness: float


@dataclass(frozen=True)
class GaConvergenceTrajectory:
    """Mean and spread of GPU allocation (%) across held-out seeds over 1,000 generations."""

    generations: tuple[int, ...]
    mean_pct: tuple[float, ...]
    min_pct: tuple[float, ...]
    max_pct: tuple[float, ...]


def recorded_consolidation_summary() -> ConsolidationSnapshotSummary:
    """Return the verified Table 4 consolidation statistics from session 2026-11-29.

    Example:
        summary = recorded_consolidation_summary()
    """
    return ConsolidationSnapshotSummary(
        loads_pct=(60, 70, 80, 90),
        fgd_nodes_mean=(776.50, 902.75, 1028.50, 1155.75),
        fgd_nodes_sd=(6.76, 8.69, 2.52, 4.03),
        bestfit_nodes_mean=(943.00, 1025.75, 1108.00, 1190.25),
        random_nodes_mean=(1209.00, 1212.00, 1213.00, 1213.00),
        kuberina_nodes_mean=(548.00, 665.75, 758.25, 1041.25),
        kuberina_nodes_sd=(2.16, 5.12, 3.86, 0.96),
        fgd_stranded_gpu=(174.82, 201.12, 230.06, 259.30),
        bestfit_stranded_gpu=(225.07, 259.37, 296.06, 330.05),
        kuberina_stranded_gpu=(181.32, 278.37, 283.06, 233.30),
    )


def load_heldout_overload_points(exp2_dir: Path) -> list[SeedOverloadPoint]:
    """Load held-out test seed (43 to 51) GPU allocation records from summary.json.

    Example:
        points = load_heldout_overload_points(Path("docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload"))
    """
    summary_file = exp2_dir / "summary.json"
    if not summary_file.is_file():
        raise FileNotFoundError(
            f"Missing summary file {summary_file}; expected exp2-overload/summary.json."
        )
    parsed_json = json.loads(summary_file.read_text(encoding="utf-8"))
    return [
        SeedOverloadPoint(
            seed_id=int(rec["seed"]),
            fgd_pct=float(rec["fgd_online_pct"]),
            phase1_pct=float(rec["phase1"]["gpu_pct"]),
            phase1_ga_pct=float(rec["phase1_ga"]["gpu_pct"]),
            phase1_gpu_placed=float(rec["phase1"]["gpu_placed"]),
            seed_fitness=float(rec["phase1"]["seed_fitness"]),
        )
        for rec in parsed_json["test_records"]
    ]


def parse_single_seed_curve(
    stderr_path: Path, seed_gpu_start: float, seed_fit_start: float
) -> list[tuple[int, float]]:
    """Extract (generation, gpu_allocation_pct) pairs from a Phase 2 GA stderr log.

    Example:
        pts = parse_single_seed_curve(Path("stderr.txt"), 6054.08, 150551614281.0)
    """
    text = stderr_path.read_text(encoding="utf-8")
    weight_match = re.search(r"([0-9.]+)\s+per GPU", text)
    if weight_match is None:
        raise ValueError(
            f"Log {stderr_path} lacks 'per GPU' weight header; expected solver stderr format."
        )
    gpu_weight = float(weight_match.group(1))
    gen_matches = re.findall(r"Gen\s+(\d+)/1000\s+\|\s+best=([0-9.]+)", text)
    return [
        (
            int(gen_s),
            100.0 * (seed_gpu_start + (seed_fit_start - float(fit_s)) / gpu_weight) / 6212.0,
        )
        for gen_s, fit_s in gen_matches
    ]


def load_heldout_ga_convergence(exp2_dir: Path) -> GaConvergenceTrajectory:
    """Aggregate generation-by-generation GPU allocation (%) across test seeds 43 to 51.

    Example:
        curve = load_heldout_ga_convergence(Path("docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload"))
    """
    points = load_heldout_overload_points(exp2_dir)
    per_seed_curves = [_seed_curve_from_point(exp2_dir, pt) for pt in points]
    generations = tuple(pt[0] for pt in per_seed_curves[0])
    return _aggregate_seed_curves(generations, per_seed_curves)


def _seed_curve_from_point(exp2_dir: Path, point: SeedOverloadPoint) -> list[tuple[int, float]]:
    stderr_file = exp2_dir / f"seed{point.seed_id}" / "phase1+ga" / "stderr.txt"
    curve = parse_single_seed_curve(stderr_file, point.phase1_gpu_placed, point.seed_fitness)
    curve.append((1000, point.phase1_ga_pct))
    return curve


def _aggregate_seed_curves(
    generations: tuple[int, ...], per_seed_curves: list[list[tuple[int, float]]]
) -> GaConvergenceTrajectory:
    step_count = len(generations)
    means = tuple(
        statistics.fmean(curve[idx][1] for curve in per_seed_curves) for idx in range(step_count)
    )
    mins = tuple(min(curve[idx][1] for curve in per_seed_curves) for idx in range(step_count))
    maxs = tuple(max(curve[idx][1] for curve in per_seed_curves) for idx in range(step_count))
    return GaConvergenceTrajectory(
        generations=generations, mean_pct=means, min_pct=mins, max_pct=maxs
    )
