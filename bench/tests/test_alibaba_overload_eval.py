"""Unit tests for Experiment 2 overload ceiling evaluation helpers (backlog X-15)."""

from pathlib import Path

from alibaba.overload_eval import (
    aggregate_test_seeds,
    parse_overload_metrics,
    read_published_fgd_130,
    strip_arrival_fields,
    summarize_series,
)


def test_read_published_fgd_130_loads_calibration_and_test_seeds(tmp_path: Path):
    csv_path = tmp_path / "analysis_allo_discrete.csv"
    csv_path.write_text(
        "workload,sc_policy,tune,seed,total_gpus,130\n"
        "openb_pod_list_default,06-FGD,1.3,42,6212,95.29\n"
        "openb_pod_list_default,06-FGD,1.3,43,6212,95.32\n"
        "openb_pod_list_default,06-FGD,1.3,44,6212,95.48\n"
        "openb_pod_list_default,05-BestFit,1.3,43,6212,93.10\n",
        encoding="utf-8",
    )
    scores = read_published_fgd_130(csv_path)
    assert scores == {42: 95.29, 43: 95.32, 44: 95.48}
    summary = summarize_series([scores[43], scores[44]])
    assert summary["mean"] == 95.40


def test_strip_arrival_fields_removes_only_arrival():
    doc = {
        "apiVersion": "kuberina.io/v1",
        "kind": "Workloads",
        "namespaces": {
            "paib-gpu": [
                {"name": "p1", "arrival": 0, "gpuMilli": 500, "requests": {"cpu": 4.0, "gpu": 1.0}},
            ]
        },
    }
    stripped = strip_arrival_fields(doc)
    decl = stripped["namespaces"]["paib-gpu"][0]
    assert "arrival" not in decl
    assert decl["gpuMilli"] == 500


def test_parse_and_aggregate_overload_metrics():
    m = parse_overload_metrics(
        "GPU Allocation: 6044.07 of 6212 GPUs (97.30%)\nFinal Fitness Score: 99.5",
        "Phase 1 (FFD): seed fitness = 100.0\nPhase 2 (GA): converged at generation 200",
        "GPU Allocation: 6044.07 of 6212 GPUs (97.30%)",
        {"metadata": {"activeNodes": 1210}, "solution": {"a": "n1"}, "unplaced": ["b"]},
    )
    assert (m["gpu_pct"], m["active_nodes"], m["pods_placed"]) == (97.30, 1210, 1)
    agg = aggregate_test_seeds(
        [
            {
                "fgd_online_pct": 95.3,
                "phase1": {"gpu_pct": 97.2, "wall_seconds": 0.4},
                "phase1_ga": {"gpu_pct": 97.4, "wall_seconds": 120.0},
            },
            {
                "fgd_online_pct": 95.5,
                "phase1": {"gpu_pct": 97.4, "wall_seconds": 0.6},
                "phase1_ga": {"gpu_pct": 97.6, "wall_seconds": 140.0},
            },
        ]
    )
    assert agg["kuberina_phase1_pct"]["mean"] == 97.3
    assert agg["kuberina_phase1_ga_pct"]["mean"] == 97.5
