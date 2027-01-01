"""Unit tests for the symmetry-broken monolithic OR-Tools CP-SAT solver."""

from __future__ import annotations

from pathlib import Path

from alibaba.yaml_io import write_yaml_document
from cpsat.blueprint_io import build_blueprint_document
from cpsat.ir_parse import load_cluster_instance
from cpsat.monolithic import SolveConfig, solve_monolithic

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DATA = REPO_ROOT / "engine" / "testdata"


def test_gpu_devices_fixture_rejects_unfit_half_gpu_pod() -> None:
    inst = load_cluster_instance(
        ENGINE_DATA / "gpu_devices_infra.yaml",
        ENGINE_DATA / "gpu_devices_workloads.yaml",
    )
    strict = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission=None))
    assert not strict.outcome.feasible

    free = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert free.outcome.optimal
    assert free.placed_pods == 8
    assert free.unplaced_pods == 1
    assert free.placed_gpu == 4.8


def test_homelab_fixture_solves_optimally() -> None:
    inst = load_cluster_instance(
        ENGINE_DATA / "homelab_infra.yaml",
        ENGINE_DATA / "homelab_workloads.yaml",
    )
    res = solve_monolithic(inst, SolveConfig(time_limit_s=10.0, num_workers=2))
    assert res.outcome.feasible
    assert res.placed_pods == 10
    assert res.unplaced_pods == 0
    beta = next(i for i, n in enumerate(inst.nodes) if n.name == "thinkcentre-beta")
    for idx, pod in enumerate(inst.pods):
        if pod.node_selector.get("usb-dongle") == "true":
            assert res.assignment[idx] == beta


def test_admission_fixture_optimizes_gpu_allocation() -> None:
    inst = load_cluster_instance(
        ENGINE_DATA / "admission_infra.yaml",
        ENGINE_DATA / "admission_workloads.yaml",
    )
    res = solve_monolithic(inst, SolveConfig(time_limit_s=10.0, num_workers=2, admission="free"))
    assert res.outcome.feasible
    assert res.placed_gpu >= 15.0
    assert res.placed_gpu <= inst.total_gpu_capacity()


def test_gang_colocate_and_all_or_nothing_admission(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": "n0", "labels": {"pool": "a"}, "allocatable": {"cpu": 8, "ram": "32Gi"}},
                {"name": "n1", "labels": {"pool": "b"}, "allocatable": {"cpu": 8, "ram": "32Gi"}},
                {"name": "n2", "labels": {"pool": "b"}, "allocatable": {"cpu": 8, "ram": "32Gi"}},
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "ai": [
                    {"name": "fit", "replicas": 2, "requests": {"cpu": 4, "ram": "8Gi"}},
                    {"name": "tight", "replicas": 3, "requests": {"cpu": 4, "ram": "8Gi"}},
                ]
            },
            "groups": [
                {"name": "g-fit", "members": ["ai/fit"], "colocate": True, "nodeSelector": {"pool": "b"}},
                {"name": "g-tight", "members": ["ai/tight"], "colocate": True},
            ],
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert res.outcome.optimal
    fit_nodes = {res.assignment[i] for i, p in enumerate(inst.pods) if p.group_name == "g-fit"}
    tight_nodes = {res.assignment[i] for i, p in enumerate(inst.pods) if p.group_name == "g-tight" and i in res.assignment}
    assert len(fit_nodes) == 1
    assert inst.nodes[next(iter(fit_nodes))].labels["pool"] == "b"
    assert tight_nodes == set()


def test_topology_spread_minimizes_skew_to_zero(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": "n0", "zone": "az-1", "allocatable": {"cpu": 8, "ram": "16Gi"}},
                {"name": "n1", "zone": "az-2", "allocatable": {"cpu": 8, "ram": "16Gi"}},
            ]
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "web": [
                    {
                        "name": "api",
                        "replicas": 4,
                        "requests": {"cpu": 1, "ram": "2Gi"},
                        "topologySpread": {"maxSkew": 0, "topologyKey": "topology.kubernetes.io/zone"},
                    }
                ]
            }
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2))
    assert res.outcome.optimal
    counts = [sum(1 for n in res.assignment.values() if n == idx) for idx in (0, 1)]
    assert counts == [2, 2]


def test_pack_memory_by_request_vs_limit(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document({"nodes": [{"name": "n0", "allocatable": {"cpu": 32, "ram": "64Gi"}}]}, infra, "t")
    write_yaml_document(
        {
            "namespaces": {
                "app": [
                    {
                        "name": "w",
                        "replicas": 16,
                        "requests": {"cpu": 1, "ram": "4Gi"},
                        "limits": {"ram": "8Gi"},
                    }
                ]
            }
        },
        work,
        "t",
    )
    req_inst = load_cluster_instance(infra, work, pack_memory_by="request")
    req_res = solve_monolithic(req_inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert req_res.placed_pods == 16
    bp_req = build_blueprint_document(req_inst, req_res.assignment, req_res.outcome.feasible, "free")
    assert bp_req["memoryLimits"]["n0"] == {"limits": 128.0, "allocatable": 64.0, "overcommitted": True}  # type: ignore[index]

    lim_inst = load_cluster_instance(infra, work, pack_memory_by="limit")
    lim_res = solve_monolithic(lim_inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert lim_res.placed_pods == 8
    bp_lim = build_blueprint_document(lim_inst, lim_res.assignment, lim_res.outcome.feasible, "free")
    assert bp_lim["metadata"]["packMemoryBy"] == "limit"  # type: ignore[index]
    assert bp_lim["memoryLimits"]["n0"] == {"limits": 64.0, "allocatable": 64.0, "overcommitted": False}  # type: ignore[index]


def test_whole_gpu_only_skips_device_variables(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {"nodes": [{"name": "n0", "allocatable": {"cpu": 64, "ram": "256Gi", "gpu": 8}, "gpuDevices": 8}]},
        infra,
        "t",
    )
    write_yaml_document(
        {"namespaces": {"ai": [{"name": "w", "replicas": 8, "requests": {"cpu": 2, "ram": "4Gi", "gpu": 1}}]}},
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert res.outcome.optimal
    assert res.placed_pods == 8
    assert res.card_loads[0] == [1000] * 8
    # Only x, placed, active variables (no 64 dev_* or 8 cl_* vars).
    assert res.num_vars == 17


def test_mixed_whole_and_fractional_cards_stay_separate(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {"nodes": [{"name": "n0", "allocatable": {"cpu": 32, "ram": "128Gi", "gpu": 2}, "gpuDevices": 2}]},
        infra,
        "t",
    )
    write_yaml_document(
        {
            "namespaces": {
                "ai": [
                    {"name": "whole", "replicas": 1, "requests": {"cpu": 2, "ram": "4Gi", "gpu": 1}},
                    {"name": "f600", "replicas": 2, "requests": {"cpu": 1, "ram": "2Gi", "gpu": 1}, "gpuMilli": 600},
                ]
            }
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    strict = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission=None))
    assert not strict.outcome.feasible

    free = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    assert free.outcome.optimal
    assert free.placed_gpu == 1.6
    assert free.card_loads[0] in ([600, 1000], [1000, 600])


def test_hint_and_verify_blueprint_modes() -> None:
    inst = load_cluster_instance(
        ENGINE_DATA / "gpu_devices_infra.yaml",
        ENGINE_DATA / "gpu_devices_workloads.yaml",
    )
    legal = {i: 0 for i in range(8)}
    verified = solve_monolithic(
        inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free", fix_assignment=legal)
    )
    assert verified.outcome.optimal
    assert verified.placed_pods == 8
    assert verified.placed_gpu == 4.8

    illegal = {i: 0 for i in range(9)}
    rejected = solve_monolithic(
        inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free", fix_assignment=illegal)
    )
    assert not rejected.outcome.feasible

    warm = solve_monolithic(
        inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free", hint_assignment=legal)
    )
    assert warm.outcome.optimal
    assert warm.placed_pods == 8


def test_compact_anti_affinity_avoids_colocation(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "nodes": [
                {"name": f"n{i}", "allocatable": {"cpu": 8, "ram": "16Gi"}}
                for i in range(4)
            ]
        },
        infra,
        "t",
    )
    # 35 replicas of self-anti-affinity -> 595 pairs (> PAIRWISE_ANTI_AFFINITY_LIMIT=500).
    write_yaml_document(
        {
            "namespaces": {
                "svc": [
                    {
                        "name": "a",
                        "replicas": 4,
                        "requests": {"cpu": 1, "ram": "1Gi"},
                        "antiAffinity": ["svc/a"],
                    },
                    {
                        "name": "b",
                        "replicas": 35,
                        "requests": {"cpu": 0.1, "ram": "0.1Gi"},
                        "antiAffinity": ["svc/b"],
                    },
                ]
            }
        },
        work,
        "t",
    )
    inst = load_cluster_instance(infra, work)
    res = solve_monolithic(inst, SolveConfig(time_limit_s=10.0, num_workers=2))
    assert res.outcome.feasible
    a_nodes = [res.assignment[i] for i, p in enumerate(inst.pods) if p.declaration == "svc/a"]
    assert len(set(a_nodes)) == 4


def test_complete_card_hints_on_admission_fixture() -> None:
    inst = load_cluster_instance(
        ENGINE_DATA / "admission_infra.yaml",
        ENGINE_DATA / "admission_workloads.yaml",
    )
    seed = solve_monolithic(inst, SolveConfig(time_limit_s=5.0, num_workers=2, admission="free"))
    warm = solve_monolithic(
        inst,
        SolveConfig(time_limit_s=5.0, num_workers=2, admission="free", hint_assignment=seed.assignment),
    )
    assert warm.outcome.feasible
    assert warm.placed_gpu >= seed.placed_gpu
