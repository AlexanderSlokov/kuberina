"""Tests for POP + CP-SAT, sub-cluster sampling, and `kuberina check` parity."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from alibaba.yaml_io import write_yaml_document
from cpsat.blueprint_io import build_blueprint_document, run_kuberina_check, write_blueprint
from cpsat.compare import CompareRequest, run_comparison
from cpsat.ir_parse import load_cluster_instance
from cpsat.monolithic import SolveConfig, solve_monolithic
from cpsat.pop_solver import (
    PopConfig,
    _derive_pop_status,
    compute_subproblem_budget,
    partition_cluster,
    solve_pop,
)
from cpsat.subcluster import sample_subcluster

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DATA = REPO_ROOT / "engine" / "testdata"


def _find_kuberina_bin() -> Path | None:
    names = ("kuberina.exe", "kuberina") if sys.platform == "win32" else ("kuberina",)
    for name in names:
        candidate = REPO_ROOT / "bin" / name
        if candidate.exists() and not _is_foreign_binary(candidate):
            return candidate
    return None


def _is_foreign_binary(path: Path) -> bool:
    if sys.platform != "win32":
        return False
    with path.open("rb") as stream:
        return stream.read(4) == b"\x7fELF"


def test_pop_partition_keeps_gang_members_together(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": f"n{i}", "allocatable": {"cpu": 8, "ram": "32Gi", "gpu": 4}, "gpuDevices": 4}
                for i in range(4)
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "ai": [
                    {"name": "gang", "replicas": 2, "requests": {"cpu": 2, "ram": "8Gi", "gpu": 1}},
                    {"name": "half", "replicas": 12, "requests": {"cpu": 1, "ram": "2Gi", "gpu": 1}, "gpuMilli": 500},
                ]
            },
            "groups": [{"name": "g0", "members": ["ai/gang"], "colocate": True}],
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    parts, deferred = partition_cluster(inst, partitions=2, seed=42)
    assert deferred == []
    gang_set = set(inst.groups[0].pod_indices)
    hits = [i for i, (_n, p_ids) in enumerate(parts) if gang_set.issubset(p_ids)]
    assert len(hits) == 1


def test_pop_respects_residual_card_capacities(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": f"n{i}", "allocatable": {"cpu": 16, "ram": "64Gi", "gpu": 2}, "gpuDevices": 2}
                for i in range(2)
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "inf": [
                    {"name": "s", "replicas": 4, "requests": {"cpu": 1, "ram": "2Gi", "gpu": 1}, "gpuMilli": 600},
                    {"name": "b", "replicas": 1, "requests": {"cpu": 1, "ram": "2Gi", "gpu": 1}, "gpuMilli": 500},
                ]
            }
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_pop(inst, PopConfig(partitions=2, time_limit_s=5.0, num_workers=2, admission="free"))
    assert res.status == "FEASIBLE"
    assert res.feasible
    assert res.placed_pods == 4
    assert res.unplaced_pods == 1


def test_pop_status_reports_unknown_on_free_timeout() -> None:
    status, feasible = _derive_pop_status("free", 0, 10, [{"status": "UNKNOWN"}], None)
    assert status == "UNKNOWN"
    assert not feasible


def test_pop_skips_oversized_residual_cleanly(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": f"n{i}", "allocatable": {"cpu": 2, "ram": "4Gi"}}
                for i in range(2)
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "app": [{"name": "p", "replicas": 6, "requests": {"cpu": 1, "ram": "1Gi"}}]
            }
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_pop(
        inst,
        PopConfig(partitions=2, time_limit_s=5.0, num_workers=2, admission="free", max_residual_pairs=1),
    )
    assert res.feasible
    assert res.status == "FEASIBLE"
    assert res.residual_outcome is not None
    assert res.residual_outcome["status"] == "SKIPPED_OVER_BUDGET"


def test_pop_wave_budget_respects_total_time() -> None:
    assert compute_subproblem_budget(
        16, PopConfig(partitions=16, time_limit_s=30.0, num_workers=8, residual_time_fraction=0.25)
    ) == (4, 2, 5.625)
    assert compute_subproblem_budget(
        32, PopConfig(partitions=32, time_limit_s=300.0, num_workers=8, residual_time_fraction=0.25)
    ) == (4, 2, 28.125)
    assert compute_subproblem_budget(
        4, PopConfig(partitions=4, time_limit_s=30.0, num_workers=8, residual_time_fraction=0.25)
    ) == (4, 2, 22.5)
    assert compute_subproblem_budget(
        4, PopConfig(partitions=4, time_limit_s=30.0, num_workers=1, residual_time_fraction=0.25)
    ) == (1, 1, 5.625)


def test_pop_residual_places_remaining_members_of_satisfied_gang(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {"nodes": [{"name": "n0", "allocatable": {"cpu": 16, "ram": "64Gi"}}]},
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {"ai": [{"name": "g", "replicas": 6, "requests": {"cpu": 1, "ram": "2Gi"}}]},
            "groups": [{"name": "g0", "members": ["ai/g"], "min_members": 4}],
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    prior = {0: 0, 1: 0, 2: 0, 3: 0}
    res = solve_monolithic(
        inst,
        SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"),
        pod_subset=(4, 5),
        prior_assignment=prior,
    )
    assert res.outcome.optimal
    assert res.placed_pods == 2


def test_pop_residual_locks_colocate_gang_to_prior_node(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": "n0", "allocatable": {"cpu": 16, "ram": "64Gi"}},
                {"name": "n1", "allocatable": {"cpu": 16, "ram": "64Gi"}},
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {"ai": [{"name": "g", "replicas": 4, "requests": {"cpu": 1, "ram": "2Gi"}}]},
            "groups": [{"name": "g0", "members": ["ai/g"], "min_members": 2, "colocate": True}],
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    prior = {0: 1, 1: 1}
    res = solve_monolithic(
        inst,
        SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"),
        pod_subset=(2, 3),
        prior_assignment=prior,
    )
    assert res.outcome.optimal
    assert res.assignment == {2: 1, 3: 1}
    kuberina_bin = _find_kuberina_bin()
    if kuberina_bin is not None:
        merged = {**prior, **res.assignment}
        bp_path = tmp_path / "bp.yaml"
        write_blueprint(build_blueprint_document(inst, merged, True, "free"), bp_path, "test")
        out = run_kuberina_check(kuberina_bin, infra, work, bp_path, require_all_assigned=False)
        assert "Check passed: 0 hard constraint violations." in out


def test_compare_runs_isolated_cpsat_subprocesses_with_rss(tmp_path: Path) -> None:
    req = CompareRequest(
        infra=ENGINE_DATA / "homelab_infra.yaml",
        workloads=ENGINE_DATA / "homelab_workloads.yaml",
        out_dir=tmp_path / "cmp",
        solver=None,
        kuberina=_find_kuberina_bin(),
        budgets=(5.0,),
        threads=2,
        partitions=2,
        partition_strategy="random",
        admission=None,
        headroom=None,
        pack_memory_by="request",
        modes=("cpsat_monolithic", "cpsat_pop"),
        seed=42,
    )
    payload = run_comparison(req)
    rows = payload["rows"]
    assert len(rows) == 2  # type: ignore[arg-type]
    for row in rows:  # type: ignore[attr-defined]
        assert row["placed_pods"] == 10
        assert row["peak_rss_mb"] > 0.0


def test_sample_subcluster_is_deterministic_and_stratified() -> None:
    infra = {
        "apiVersion": "kuberina.io/v1",
        "kind": "Infrastructure",
        "nodes": [
            {"name": f"a{i}", "labels": {"gpu-model": "A100"}, "allocatable": {"cpu": 64, "ram": "256Gi", "gpu": 8}, "gpuDevices": 8}
            for i in range(10)
        ]
        + [
            {"name": f"t{i}", "labels": {"gpu-model": "T4"}, "allocatable": {"cpu": 32, "ram": "128Gi", "gpu": 2}, "gpuDevices": 2}
            for i in range(10)
        ],
    }
    workloads = {
        "apiVersion": "kuberina.io/v1",
        "kind": "Workloads",
        "namespaces": {
            "paib": [
                {"name": f"p{i}", "arrival": i, "requests": {"cpu": 4, "ram": "8Gi", "gpu": 1}, "gpuMilli": 500}
                for i in range(80)
            ]
        },
    }
    sub_i1, sub_w1 = sample_subcluster(infra, workloads, num_nodes=6, load_percent=80, seed=7)
    sub_i2, sub_w2 = sample_subcluster(infra, workloads, num_nodes=6, load_percent=80, seed=7)
    assert sub_i1 == sub_i2
    assert sub_w1 == sub_w2
    models = [n["labels"]["gpu-model"] for n in sub_i1["nodes"]]  # type: ignore[index]
    assert models.count("A100") == 3
    assert models.count("T4") == 3
    decls = sub_w1["namespaces"]["paib"]  # type: ignore[index]
    assert all("arrival" not in d for d in decls)


@pytest.mark.parametrize(
    ("infra_name", "work_name", "admission", "mode"),
    [
        ("homelab_infra.yaml", "homelab_workloads.yaml", None, "monolithic"),
        ("homelab_infra.yaml", "homelab_workloads.yaml", None, "pop"),
        ("gpu_devices_infra.yaml", "gpu_devices_workloads.yaml", "free", "monolithic"),
        ("admission_infra.yaml", "admission_workloads.yaml", "free", "monolithic"),
        ("admission_infra.yaml", "admission_workloads.yaml", "free", "pop"),
    ],
)
def test_blueprints_pass_kuberina_check(
    tmp_path: Path, infra_name: str, work_name: str, admission: str | None, mode: str
) -> None:
    kuberina_bin = _find_kuberina_bin()
    if kuberina_bin is None:
        pytest.skip("bin/kuberina not built")
    infra = ENGINE_DATA / infra_name
    work = ENGINE_DATA / work_name
    inst = load_cluster_instance(infra, work)
    if mode == "monolithic":
        res = solve_monolithic(inst, SolveConfig(time_limit_s=10.0, num_workers=2, admission=admission))
        assignment, feasible = res.assignment, res.outcome.feasible
    else:
        pop_res = solve_pop(inst, PopConfig(partitions=2, time_limit_s=10.0, num_workers=2, admission=admission))
        assignment, feasible = pop_res.assignment, pop_res.feasible
    bp_path = tmp_path / "blueprint.yaml"
    write_blueprint(build_blueprint_document(inst, assignment, feasible, admission), bp_path, "test")
    out = run_kuberina_check(kuberina_bin, infra, work, bp_path, require_all_assigned=admission is None)
    assert "Check passed: 0 hard constraint violations." in out
