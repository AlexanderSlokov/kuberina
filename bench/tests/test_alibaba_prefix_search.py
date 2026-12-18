"""Tests for the X-7 arrival-prefix search."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from alibaba.prefix_search import (
    FEASIBLE_MARKER,
    INFEASIBLE_MARKER,
    PHASE1_ONLY,
    PHASE1_WITH_GA,
    PrefixSolver,
    cluster_gpu_milli,
    declarations_in_arrival_order,
    longest_feasible_prefix,
    non_monotone_pairs,
    prefix_document,
    probe_recording,
    shortest_prefix_over_capacity,
    verdicts_of,
)
from alibaba.yaml_io import read_yaml_document

WORKLOADS = {
    "apiVersion": "kuberina.io/v1",
    "kind": "Workloads",
    "namespaces": {
        "paib-gpu": [
            {
                "name": "pod-b",
                "arrival": 1,
                "requests": {"cpu": 1, "gpu": 1},
                "gpuMilli": 500,
            },
            {"name": "pod-a", "arrival": 0, "requests": {"cpu": 1, "gpu": 1}},
        ],
        "cpu-only": [{"name": "pod-c", "arrival": 2, "requests": {"cpu": 1}}],
    },
}


class FakeSolverRunner:
    """Answers feasible up to `fits` Pods, under the configs whose flags it is given."""

    def __init__(
        self, fits_without_ga: int, fits_with_ga: int, exit_code: int | None = None
    ) -> None:
        self._fits = {True: fits_without_ga, False: fits_with_ga}
        self._exit_code = exit_code
        self.calls: list[Sequence[str]] = []

    def run(self, arguments: Sequence[str], workdir: Path) -> tuple[int, str, str]:
        self.calls.append(arguments)
        if self._exit_code is not None:
            return self._exit_code, "", "failed to parse infra"
        workloads_idx = list(arguments).index("--workloads") + 1
        pods = len(read_yaml_document(Path(arguments[workloads_idx]))["namespaces"]["paib-gpu"])
        feasible = pods <= self._fits["--no-ga" in arguments]
        stderr = "Phase 1 (FFD): seed fitness = 12.5000\nPhase 2 (GA): converged at generation 3\n"
        return (
            (0, FEASIBLE_MARKER, stderr) if feasible else (1, INFEASIBLE_MARKER, stderr)
        )


def _single_namespace(count: int) -> dict[str, object]:
    pods = [
        {"name": f"pod-{i}", "arrival": i, "requests": {"gpu": 1}} for i in range(count)
    ]
    return {
        "apiVersion": "kuberina.io/v1",
        "kind": "Workloads",
        "namespaces": {"paib-gpu": pods},
    }


def test_declarations_sort_by_arrival_across_namespaces():
    names = [d["name"] for _, d in declarations_in_arrival_order(WORKLOADS)]
    assert names == ["pod-a", "pod-b", "pod-c"]


def test_declaration_with_replicas_is_rejected_with_its_name():
    workloads = {"namespaces": {"a": [{"name": "web", "arrival": 0, "replicas": 3}]}}
    with pytest.raises(ValueError, match=r"'web'.*replicas=3"):
        declarations_in_arrival_order(workloads)


def test_prefix_keeps_header_and_groups_by_namespace():
    document = prefix_document(WORKLOADS, declarations_in_arrival_order(WORKLOADS), 2)
    assert document["kind"] == "Workloads"
    assert [d["name"] for d in document["namespaces"]["paib-gpu"]] == ["pod-a", "pod-b"]
    assert "cpu-only" not in document["namespaces"]


def test_cluster_gpu_counts_devices_in_milli():
    assert (
        cluster_gpu_milli({"nodes": [{"gpuDevices": 2}, {"gpuDevices": 8}, {}]})
        == 10000
    )


def test_upper_bound_counts_fractional_demand():
    ordered = declarations_in_arrival_order(WORKLOADS)
    assert shortest_prefix_over_capacity(ordered, 1400) == 2
    assert shortest_prefix_over_capacity(ordered, 1500) == 4


def test_binary_search_probes_each_length_once():
    probed: list[int] = []
    boundary = longest_feasible_prefix(
        0, 64, lambda n: probed.append(n) is None and n <= 20
    )
    assert boundary == 20
    assert len(probed) == len(set(probed)) == 6


def test_binary_search_rejects_inverted_bounds():
    with pytest.raises(ValueError, match=r"bounds 5 and 5"):
        longest_feasible_prefix(5, 5, lambda n: True)


def test_non_monotone_pairs_names_shorter_failure_and_longer_success():
    assert non_monotone_pairs({5: False, 9: True, 12: False}) == [(5, 9)]
    assert non_monotone_pairs({5: True, 9: False}) == []


def test_ga_search_records_phase1_on_every_probe(tmp_path):
    runner = FakeSolverRunner(fits_without_ga=3, fits_with_ga=5)
    solver = PrefixSolver(
        _single_namespace(8), tmp_path / "infra.yaml", tmp_path, runner
    )
    boundary = longest_feasible_prefix(
        0, 8, probe_recording(solver, PHASE1_WITH_GA, [PHASE1_ONLY])
    )
    assert boundary == 5
    assert (
        verdicts_of(solver, PHASE1_ONLY).keys()
        == verdicts_of(solver, PHASE1_WITH_GA).keys()
    )
    assert verdicts_of(solver, PHASE1_ONLY)[4] is False


def test_solve_runs_once_per_length_and_config_and_logs_json(tmp_path):
    runner = FakeSolverRunner(fits_without_ga=3, fits_with_ga=3)
    solver = PrefixSolver(
        _single_namespace(4), tmp_path / "infra.yaml", tmp_path, runner
    )
    solver.solve(2, PHASE1_ONLY)
    outcome = solver.solve(2, PHASE1_ONLY)
    assert len(runner.calls) == 1
    logged = json.loads((tmp_path / "probes.jsonl").read_text().splitlines()[0])
    assert logged["seed_fitness"] == 12.5 and logged["feasible"] is True
    assert outcome.ga_summary == "Phase 2 (GA): converged at generation 3"
    assert (tmp_path / "00002-phase1" / "stderr.txt").exists()


def test_exit_without_verdict_marker_raises_with_code(tmp_path):
    runner = FakeSolverRunner(fits_without_ga=3, fits_with_ga=3, exit_code=1)
    solver = PrefixSolver(
        _single_namespace(4), tmp_path / "infra.yaml", tmp_path, runner
    )
    with pytest.raises(RuntimeError, match=r"prefix 2: exit code 1.*failed to parse"):
        solver.solve(2, PHASE1_WITH_GA)
