"""Unit tests for CP-SAT IR v1 quantity parsing and instance loading."""

from __future__ import annotations

from pathlib import Path

import pytest
from alibaba.yaml_io import write_yaml_document
from cpsat.ir_model import CapacityVec, NodeSpec, resolve_topology_domain
from cpsat.ir_parse import load_cluster_instance
from cpsat.quantity import QuantityContext, parse_quantity, scale_capacity, scale_demand


def test_parse_quantity_variants() -> None:
    assert parse_quantity("2500m", QuantityContext.CPU) == pytest.approx(2.5)
    assert parse_quantity("512Mi", QuantityContext.MEMORY) == pytest.approx(0.5)
    assert parse_quantity("2Ti", QuantityContext.MEMORY) == pytest.approx(2048.0)
    assert parse_quantity("1024Ki", QuantityContext.MEMORY) == pytest.approx(1.0 / 1024.0)
    assert parse_quantity("5G", QuantityContext.THROUGHPUT) == pytest.approx(5000.0)
    assert parse_quantity("250M", QuantityContext.THROUGHPUT) == pytest.approx(250.0)
    assert parse_quantity("1500k", QuantityContext.THROUGHPUT) == pytest.approx(1.5)


@pytest.mark.parametrize("bad", ["", "-1", "500X", True, "abcMi"])
def test_parse_quantity_rejects_invalid_values(bad: object) -> None:
    with pytest.raises(ValueError):
        parse_quantity(bad, QuantityContext.MEMORY)


def test_scale_helpers_are_sound() -> None:
    assert scale_demand(1.0001) == 1001
    assert scale_capacity(1.0009) == 1000
    assert scale_demand(0.0) == 0


def test_load_rejects_observed_alias(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document({"nodes": [{"name": "n1", "allocatable": {"cpu": 4, "ram": "16Gi"}}]}, infra, "t")
    write_yaml_document(
        {"namespaces": {"ns": [{"name": "app", "requests": {"cpu": 1, "ram": "2Gi"}, "observed": {}}]}},
        work,
        "t",
    )
    with pytest.raises(ValueError, match="observed"):
        load_cluster_instance(infra, work)


def test_phase0_headroom_and_memory_packing(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document(
        {
            "apiVersion": "kuberina.io/v1",
            "kind": "Infrastructure",
            "nodes": [{"name": "n1", "allocatable": {"cpu": 10, "ram": "64Gi"}}],
            "daemonsets": [{"name": "ds", "resources": {"cpu": 2, "ram": "4Gi"}}],
        },
        infra,
        "t",
    )
    write_yaml_document(
        {
            "apiVersion": "kuberina.io/v1",
            "kind": "Workloads",
            "namespaces": {
                "a": [
                    {
                        "name": "p",
                        "replicas": 2,
                        "requests": {"cpu": 1, "ram": "4Gi"},
                        "limits": {"ram": "8Gi"},
                        "usage": {"p99": {"ram": "6Gi"}, "peak": {"ram": "7Gi"}},
                    },
                    {"name": "nolim", "requests": {"cpu": 1, "ram": "2Gi"}},
                ]
            },
        },
        work,
        "t",
    )
    p99 = load_cluster_instance(infra, work, headroom_pct=20.0, pack_memory_by="usage-p99")
    assert p99.nodes[0].net_capacity.cpu == pytest.approx(8.0)
    assert p99.nodes[0].plan_capacity.cpu == pytest.approx(6.4)
    assert p99.nodes[0].net_capacity.ram == pytest.approx(60.0)
    assert p99.pods[0].identity == "a/p-0000"
    assert p99.pods[0].requests.ram == pytest.approx(6.0)
    assert p99.pods[2].identity == "a/nolim-0"
    assert p99.pods[2].requests.ram == pytest.approx(2.0)

    lim = load_cluster_instance(infra, work, pack_memory_by="limit")
    assert lim.pods[0].requests.ram == pytest.approx(8.0)
    assert len(lim.warnings) == 1
    assert "nolim" in lim.warnings[0]


def test_group_selector_conflict_raises(tmp_path: Path) -> None:
    infra = tmp_path / "infra.yaml"
    work = tmp_path / "work.yaml"
    write_yaml_document({"nodes": [{"name": "n1", "labels": {"tier": "a"}}]}, infra, "t")
    write_yaml_document(
        {
            "namespaces": {"ns": [{"name": "p", "nodeSelector": {"tier": "b"}}]},
            "groups": [{"name": "g", "members": ["ns/p"], "nodeSelector": {"tier": "a"}}],
        },
        work,
        "t",
    )
    with pytest.raises(ValueError, match="conflicts with group"):
        load_cluster_instance(infra, work)


def test_topology_domain_mapping() -> None:
    node = NodeSpec(
        name="host-7",
        zone="",
        rack="",
        labels={
            "topology.kubernetes.io/zone": "az-b",
            "kuberina.io/rack": "r2",
            "custom/pool": "fast",
        },
        taints=frozenset(),
        net_capacity=CapacityVec(),
        plan_capacity=CapacityVec(),
        gpu_devices=None,
    )
    assert resolve_topology_domain(node, "topology.kubernetes.io/zone") == "az-b"
    assert resolve_topology_domain(node, "kuberina.io/rack") == "r2"
    assert resolve_topology_domain(node, "kubernetes.io/hostname") == "host-7"
    assert resolve_topology_domain(node, "custom/pool") == "fast"
