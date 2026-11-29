"""Unit tests for Experiment 1 consolidation prefix slicing and scoring (backlog X-14)."""

from alibaba.consolidation_eval import (
    build_manifest_workloads,
    evaluate_placement,
    slice_prefix_rows,
)
from alibaba.trace_csv import TracePod


def test_slice_prefix_rows_stops_at_load_threshold():
    rows = [
        {"pod": "paib-gpu/a-0", "source_pod": "a", "gpu_milli": "400"},
        {"pod": "paib-gpu/b-0", "source_pod": "b", "gpu_milli": "300"},
        {"pod": "paib-gpu/c-0", "source_pod": "c", "gpu_milli": "200"},
    ]
    assert [r["pod"] for r in slice_prefix_rows(rows, 1000, 70)] == [
        "paib-gpu/a-0",
        "paib-gpu/b-0",
    ]


def test_manifest_workloads_omit_arrival_and_preserve_gpu_milli():
    pods = {"p1": TracePod("p1", 4000, 8192, 1, 600)}
    doc = build_manifest_workloads(
        [{"pod": "paib-gpu/p1-0", "source_pod": "p1"}], pods
    )
    decl = doc["namespaces"]["paib-gpu"][0]
    assert "arrival" not in decl
    assert decl["gpuMilli"] == 600


def test_evaluate_placement_counts_active_nodes_and_stranding():
    pods = {
        "p1": TracePod("p1", 4000, 8192, 1, 600),
        "p2": TracePod("p2", 4000, 8192, 1, 400),
    }
    rows = [
        {"pod": "ns/p1-0", "source_pod": "p1"},
        {"pod": "ns/p2-0", "source_pod": "p2"},
    ]
    # Sharing one device strands 0.0; split across two nodes strands 0.4 + 0.6 = 1.0.
    together = evaluate_placement(
        rows, {"ns/p1-0": "n1", "ns/p2-0": "n1"}, pods, {"n1": 2, "n2": 2}
    )
    apart = evaluate_placement(
        rows, {"ns/p1-0": "n1", "ns/p2-0": "n2"}, pods, {"n1": 2, "n2": 2}
    )
    assert (together.active_nodes, together.stranded_gpu) == (1, 0.0)
    assert (apart.active_nodes, apart.stranded_gpu) == (2, 1.0)
