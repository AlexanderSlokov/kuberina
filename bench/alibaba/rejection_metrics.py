"""E1 and E2 figures for each policy and each Kuberina blueprint (backlog X-6).

Every policy is measured with one rule, the simulator's own. For E1, the arrived GPU
share at the first rejection includes the rejected Pod, as the `Arrived GPU Milli` value
of the simulator's `[Alloc]` line does. For E2, the GPU allocation is the GPU demand of
the placed Pods over the cluster's GPU capacity.

Usage, from `bench/`:

    uv run --with pyyaml python -m alibaba.rejection_metrics \\
        --sequence alibaba/out/seed42/sequence.csv --infra alibaba/out/seed42/infra.yaml \\
        --blueprint walk=walk/kuberina_solution.yaml
"""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TextIO

from alibaba.prefix_search import cluster_gpu_milli
from alibaba.yaml_io import read_yaml_document

POLICY_COLUMN_PREFIX = "node_"


@dataclass(frozen=True)
class SequenceEntry:
    """One arrival of `sequence.csv`: its index, IR identity, GPU demand, and policy nodes."""

    index: int
    pod: str
    gpu_milli: int
    nodes: dict[str, str]  # policy -> node, empty when the policy rejected the Pod


@dataclass(frozen=True)
class PolicyOutcome:
    """What one policy or blueprint did with the arrivals."""

    first_rejection: int | None
    arrived_gpu_percent_at_first_rejection: float | None
    rejected: int
    gpu_allocation_percent: float


def read_sequence(stream: TextIO) -> list[SequenceEntry]:
    """Read `sequence.csv` as written by the adapter.

    Example:
        >>> import io
        >>> text = "arrival_index,pod,gpu_milli,node_FGD\\n0,ns/p-0,500,n1\\n"
        >>> read_sequence(io.StringIO(text))[0].nodes
        {'FGD': 'n1'}
    """
    return [_entry(row) for row in csv.DictReader(stream)]


def _entry(row: dict[str, str]) -> SequenceEntry:
    nodes = {
        column.removeprefix(POLICY_COLUMN_PREFIX): node
        for column, node in row.items()
        if column.startswith(POLICY_COLUMN_PREFIX)
    }
    return SequenceEntry(
        int(row["arrival_index"]), row["pod"], int(row["gpu_milli"]), nodes
    )


def outcome_of(
    entries: Sequence[SequenceEntry],
    is_placed: Callable[[SequenceEntry], bool],
    capacity_milli: int,
) -> PolicyOutcome:
    """Measure one policy, given which arrivals it placed.

    Example:
        >>> entries = [SequenceEntry(0, "a", 600, {}), SequenceEntry(1, "b", 600, {})]
        >>> outcome_of(entries, lambda e: e.pod == "a", 1000).arrived_gpu_percent_at_first_rejection
        120.0
    """
    arrived, first, arrived_at_first = 0, None, None
    for entry in entries:
        arrived += entry.gpu_milli
        if first is None and not is_placed(entry):
            first, arrived_at_first = entry.index, _percent(arrived, capacity_milli)
    placed = [entry for entry in entries if is_placed(entry)]
    return PolicyOutcome(
        first_rejection=first,
        arrived_gpu_percent_at_first_rejection=arrived_at_first,
        rejected=len(entries) - len(placed),
        gpu_allocation_percent=_percent(
            sum(e.gpu_milli for e in placed), capacity_milli
        ),
    )


def _percent(part: int, whole: int) -> float:
    return round(part / whole * 100, 2)


def policy_outcomes(
    entries: Sequence[SequenceEntry], capacity_milli: int
) -> dict[str, PolicyOutcome]:
    """Measure every simulator policy that `sequence.csv` has a column for."""
    policies = entries[0].nodes if entries else {}
    return {
        policy: outcome_of(entries, _placed_by(policy), capacity_milli)
        for policy in policies
    }


def _placed_by(policy: str) -> Callable[[SequenceEntry], bool]:
    return lambda entry: entry.nodes[policy] != ""


def blueprint_outcome(
    entries: Sequence[SequenceEntry], blueprint: dict[str, object], capacity_milli: int
) -> PolicyOutcome:
    """Measure a Kuberina blueprint by its `unplaced` list.

    Example:
        >>> entries = [SequenceEntry(0, "a", 600, {}), SequenceEntry(1, "b", 600, {})]
        >>> blueprint_outcome(entries, {"unplaced": ["b"]}, 1000).first_rejection
        1
    """
    unplaced = blueprint.get("unplaced") or []
    if not isinstance(unplaced, list):
        raise ValueError(
            f"blueprint `unplaced` is a {type(unplaced).__name__}, expected a list"
        )
    declined = set(unplaced)
    return outcome_of(entries, lambda entry: entry.pod not in declined, capacity_milli)


def main(argv: Sequence[str] | None = None) -> int:
    """Print every policy's and blueprint's outcome as one JSON object."""
    arguments = _parse_arguments(argv)
    with arguments.sequence.open(encoding="utf-8") as stream:
        entries = read_sequence(stream)
    capacity = cluster_gpu_milli(read_yaml_document(arguments.infra))
    outcomes = policy_outcomes(entries, capacity)
    for spec in arguments.blueprint:
        name, path = _split_blueprint_spec(spec)
        outcomes[name] = blueprint_outcome(entries, read_yaml_document(path), capacity)
    print(json.dumps({name: asdict(o) for name, o in outcomes.items()}, indent=2))
    return 0


def _split_blueprint_spec(spec: str) -> tuple[str, Path]:
    name, separator, path = spec.partition("=")
    if not separator or not name or not path:
        raise ValueError(f"--blueprint {spec!r} must have the shape NAME=PATH")
    return name, Path(path)


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sequence", type=Path, required=True)
    parser.add_argument("--infra", type=Path, required=True)
    parser.add_argument("--blueprint", action="append", default=[], metavar="NAME=PATH")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
