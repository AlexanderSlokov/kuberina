"""Run and aggregate the 130% overload ceiling benchmark across seeds (backlog X-15).

Experiment 2 isolates seed 42 as the calibration seed and evaluates independent seeds
43 to 51 across three columns:
1. Published FGD online allocation at 130% arrived demand (`analysis_allo_discrete.csv`).
2. Kuberina Phase 1 offline BFD (`--admission free --no-ga`).
3. Kuberina Phase 1 + Phase 2 GA (`--admission free`).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from alibaba.consolidation_eval import assert_clean_inspection
from alibaba.yaml_io import read_yaml_document

DEFAULT_WORKLOAD = "openb_pod_list_default"
FGD_POLICY = "06-FGD"


def read_published_fgd_130(
    discrete_csv: Path, workload: str = DEFAULT_WORKLOAD
) -> dict[int, float]:
    """Read per-seed FGD GPU allocation (%) at 130% demand from `analysis_allo_discrete.csv`.

    Example:
        scores = read_published_fgd_130(Path("../fgd-sim/.../analysis_allo_discrete.csv"))
    """
    scores: dict[int, float] = {}
    with discrete_csv.open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if row["workload"] == workload and row["sc_policy"] == FGD_POLICY:
                scores[int(row["seed"])] = float(row["130"])
    if not scores:
        raise ValueError(
            f"no {FGD_POLICY!r} rows for {workload!r} in {discrete_csv}; expected seed rows"
        )
    return scores


def summarize_series(values: Sequence[float]) -> dict[str, float]:
    """Compute count, mean, sample stdev, min, and max for `values`.

    Example:
        >>> summarize_series([95.0, 96.0, 97.0])["mean"]
        96.0
    """
    if len(values) < 2:
        raise ValueError(f"summarize_series got {len(values)} values; expected at least 2")
    return {
        "n": float(len(values)),
        "mean": round(statistics.mean(values), 4),
        "stdev": round(statistics.stdev(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def strip_arrival_fields(workloads: Mapping[str, object]) -> dict[str, object]:
    """Return a copy of `workloads` with `arrival` removed from every declaration.

    Example:
        >>> doc = {"apiVersion": "kuberina.io/v1", "kind": "Workloads",
        ...        "namespaces": {"a": [{"name": "p", "arrival": 0, "requests": {"cpu": 1.0}}]}}
        >>> "arrival" in strip_arrival_fields(doc)["namespaces"]["a"][0]
        False
    """
    raw_ns = workloads["namespaces"]
    if not isinstance(raw_ns, Mapping):
        raise ValueError(f"namespaces is {type(raw_ns).__name__}; expected Mapping")
    cleaned: dict[str, list[dict[str, object]]] = {}
    for ns, decls in raw_ns.items():
        cleaned[str(ns)] = [
            {k: v for k, v in d.items() if k != "arrival"} for d in decls  # type: ignore[union-attr]
        ]
    header = {k: v for k, v in workloads.items() if k != "namespaces"}
    return {**header, "namespaces": cleaned}


def parse_overload_metrics(
    console_txt: str, stderr_txt: str, inspector_txt: str, blueprint: Mapping[str, object]
) -> dict[str, object]:
    """Extract GPU allocation, Pod counts, fitness, and active nodes from solver/inspector logs.

    Example:
        >>> m = parse_overload_metrics(
        ...     "GPU Allocation: 6044.07 of 6212 GPUs (97.30%)\\nFinal Fitness Score: 99.5",
        ...     "Phase 1 (FFD): seed fitness = 100.0", "GPU Allocation: 6044.07 of 6212 GPUs (97.30%)",
        ...     {"metadata": {"activeNodes": 1200}, "solution": {"a": "n1"}, "unplaced": ["b"]})
        >>> (m["gpu_pct"], m["pods_placed"], m["pods_unplaced"])
        (97.3, 1, 1)
    """
    placed, cap, pct = _parse_gpu_line(inspector_txt or console_txt)
    sol, unp = blueprint.get("solution") or {}, blueprint.get("unplaced") or []
    meta = blueprint.get("metadata") or {}
    return {
        "gpu_placed": placed,
        "gpu_capacity": cap,
        "gpu_pct": pct,
        "pods_placed": len(sol),  # type: ignore[arg-type]
        "pods_unplaced": len(unp),  # type: ignore[arg-type]
        "active_nodes": int(meta.get("activeNodes", 0)),  # type: ignore[union-attr]
        "seed_fitness": _find_float(r"seed fitness = ([\d.]+)", stderr_txt),
        "final_fitness": _find_float(
            r"(?:Final )?Fitness(?:\s+Score)?:\s*([\d.]+)", f"{console_txt}\n{stderr_txt}"
        ),
        "ga_summary": _find_ga_line(stderr_txt),
    }


def _parse_gpu_line(text: str) -> tuple[float, float, float]:
    found = re.search(r"GPU Allocation:\s*([\d.]+)\s+of\s+([\d.]+)\s+GPUs\s+\(([\d.]+)%\)", text)
    if not found:
        raise ValueError(f"missing GPU Allocation line in output: {text[-200:]!r}")
    return float(found.group(1)), float(found.group(2)), float(found.group(3))


def _find_ga_line(stderr_txt: str) -> str | None:
    lines = [ln.strip() for ln in stderr_txt.splitlines() if ln.strip().startswith("Phase 2 (GA):")]
    return lines[-1] if lines else None


def _find_float(pattern: str, text: str) -> float | None:
    found = re.search(pattern, text)
    return float(found.group(1)) if found else None


def _run_overload_config(
    solver: Path,
    inspector: Path,
    infra: Path,
    workloads: Path,
    run_dir: Path,
    extra_flags: Sequence[str],
) -> dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    sys.stderr.write(f"[overload_eval] running {run_dir.parent.name}/{run_dir.name}\n")
    sys.stderr.flush()
    sol_path = run_dir / "blueprint.yaml"
    cmd = [
        str(solver), "--infra", str(infra), "--workloads", str(workloads),
        "--out", str(sol_path), "--admission", "free", *extra_flags,
    ]
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=run_dir, capture_output=True, text=True, check=True)
    wall = round(time.perf_counter() - t0, 3)
    (run_dir / "console.txt").write_text(res.stdout, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(res.stderr, encoding="utf-8")
    return _inspect_and_pack(inspector, infra, workloads, run_dir, res.stdout, res.stderr, wall)


def _inspect_and_pack(
    inspector: Path,
    infra: Path,
    workloads: Path,
    run_dir: Path,
    stdout: str,
    stderr: str,
    wall: float,
) -> dict[str, object]:
    sol_path = run_dir / "blueprint.yaml"
    cmd = [
        sys.executable, str(inspector), "--infra", str(infra),
        "--workloads", str(workloads), "--solution", str(sol_path),
        "--output", str(run_dir / "dashboard.html"),
    ]
    insp = subprocess.run(cmd, capture_output=True, text=True, check=True)
    (run_dir / "inspector.txt").write_text(insp.stdout, encoding="utf-8")
    (run_dir / "dashboard.html").unlink(missing_ok=True)
    assert_clean_inspection(insp.stdout, require_all_assigned=False)
    bp = read_yaml_document(sol_path)
    metrics = parse_overload_metrics(stdout, stderr, insp.stdout, bp)
    metrics["wall_seconds"] = wall
    _gzip_file(sol_path)
    return metrics


def _gzip_file(path: Path) -> None:
    gz_path = path.with_suffix(path.suffix + ".gz")
    with path.open("rb") as src, gzip.open(gz_path, "wb") as dst:
        dst.write(src.read())
    path.unlink()


def _run_seed(
    seed: int, args: argparse.Namespace, fgd_scores: Mapping[int, float]
) -> dict[str, object]:
    metrics_path = args.out / f"seed{seed}" / "metrics.json"
    if metrics_path.exists():
        return json.loads(metrics_path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    infra = (args.ir_root / f"seed{seed}" / "infra.yaml").resolve()
    workloads = (args.ir_root / f"seed{seed}" / "workloads.yaml").resolve()
    seed_out = args.out / f"seed{seed}"
    p1 = _run_overload_config(
        args.solver, args.inspector, infra, workloads, seed_out / "phase1", ("--no-ga",)
    )
    ga = _run_overload_config(
        args.solver, args.inspector, infra, workloads, seed_out / "phase1+ga", ()
    )
    record = {"seed": seed, "fgd_online_pct": fgd_scores[seed], "phase1": p1, "phase1_ga": ga}
    metrics_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def aggregate_test_seeds(records: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Aggregate independent test seed records into three-column mean ± stdev statistics.

    Example:
        agg = aggregate_test_seeds(test_records)
    """
    fgd = [float(r["fgd_online_pct"]) for r in records]  # type: ignore[arg-type]
    p1 = [float(r["phase1"]["gpu_pct"]) for r in records]  # type: ignore[index]
    ga = [float(r["phase1_ga"]["gpu_pct"]) for r in records]  # type: ignore[index]
    p1_wall = [float(r["phase1"]["wall_seconds"]) for r in records]  # type: ignore[index]
    ga_wall = [float(r["phase1_ga"]["wall_seconds"]) for r in records]  # type: ignore[index]
    return {
        "fgd_online_pct": summarize_series(fgd),
        "kuberina_phase1_pct": summarize_series(p1),
        "kuberina_phase1_ga_pct": summarize_series(ga),
        "phase1_wall_seconds": summarize_series(p1_wall),
        "phase1_ga_wall_seconds": summarize_series(ga_wall),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run Experiment 2 on `--calibration-seed` and `--test-seeds`, writing `summary.json`.

    Example:
        python -m alibaba.overload_eval --ir-root alibaba/out --discrete-csv ... --out ...
    """
    args = _parse_args(argv)
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    args.solver = args.solver.resolve()
    args.inspector = args.inspector.resolve()
    fgd_scores = read_published_fgd_130(args.discrete_csv)
    cal = _run_seed(args.calibration_seed, args, fgd_scores) if args.calibration_seed else None
    test_seeds = [int(s) for s in args.test_seeds.split(",") if s.strip()]
    test_records = [_run_seed(seed, args, fgd_scores) for seed in test_seeds]
    summary: dict[str, object] = {"calibration": cal, "test_records": test_records}
    if len(test_records) >= 2:
        summary["test_aggregate"] = aggregate_test_seeds(test_records)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary.get("test_aggregate", summary)))
    return 0


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ir-root", type=Path, required=True)
    parser.add_argument("--discrete-csv", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--inspector", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--calibration-seed", type=int, default=42)
    parser.add_argument("--test-seeds", default="43,44,45,46,47,48,49,50,51")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
