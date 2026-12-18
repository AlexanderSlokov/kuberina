"""Binary search over arrival prefixes of the Alibaba instance (backlog X-7, ADR-0003).

A _prefix_ of length k holds the first k Pods in `arrival` order. The search finds the
longest prefix that the solver places in full when it plans the prefix from scratch,
without admission. Each probe is one solver run per configuration: Phase 1 alone
(`--no-ga`) and Phase 1 followed by the GA. One configuration drives the search; the
others are recorded on the same prefix, as ADR-0003 asks.

Prefix packability is monotone only for an exact solver. A heuristic may place a longer
prefix and fail a shorter one, so every probe is logged and `non_monotone_pairs` reports
the pairs that break the order.

Usage, from `bench/`:

    uv run --with pyyaml python -m alibaba.prefix_search \\
        --infra alibaba/out/seed42/infra.yaml --workloads alibaba/out/seed42/workloads.yaml \\
        --solver ../engine/target/release/kuberina-engine --out /tmp/x7
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from alibaba.demand_check import MILLI, LoadedWorkloads, declaration_gpu_milli
from alibaba.yaml_io import read_yaml_document, write_yaml_document

Declaration = Mapping[str, object]
OrderedDeclarations = Sequence[tuple[str, Declaration]]  # (namespace, declaration)

FEASIBLE_MARKER = "FEASIBLE — every hard constraint holds."
INFEASIBLE_MARKER = "INFEASIBLE — DO NOT APPLY"


@dataclass(frozen=True)
class SolveConfig:
    """One way to solve a prefix: a name for the log and the solver flags it adds."""

    name: str
    flags: tuple[str, ...]


PHASE1_ONLY = SolveConfig("phase1", ("--no-ga",))
PHASE1_WITH_GA = SolveConfig("phase1+ga", ())


@dataclass(frozen=True)
class SolveOutcome:
    """What one solver run on one prefix reported."""

    length: int
    config: str
    feasible: bool
    exit_code: int
    wall_seconds: float
    seed_fitness: float | None
    ga_summary: str | None


def declarations_in_arrival_order(
    workloads: LoadedWorkloads,
) -> list[tuple[str, Declaration]]:
    """Every declaration with its namespace, sorted by `arrival`.

    Example:
        >>> declarations_in_arrival_order({"namespaces": {"a": [
        ...     {"name": "late", "arrival": 1}, {"name": "early", "arrival": 0}]}})[0][1]["name"]
        'early'
    """
    pairs = [
        (namespace, declaration)
        for namespace, declarations in workloads["namespaces"].items()
        for declaration in declarations
    ]
    for _, declaration in pairs:
        _require_single_arrival(declaration)
    return sorted(pairs, key=lambda pair: int(pair[1]["arrival"]))  # type: ignore[call-overload]


def _require_single_arrival(declaration: Declaration) -> None:
    # WHY: a prefix counts Pods; a declaration with replicas would count as one.
    if "arrival" not in declaration or int(declaration.get("replicas", 1)) != 1:  # type: ignore[call-overload]
        raise ValueError(
            f"declaration {declaration.get('name')!r} has arrival={declaration.get('arrival')!r}, "
            f"replicas={declaration.get('replicas', 1)!r}; expected an arrival and one replica"
        )


def prefix_document(
    workloads: LoadedWorkloads, ordered: OrderedDeclarations, length: int
) -> dict[str, object]:
    """A Workloads document holding the first `length` declarations of `ordered`.

    Example:
        >>> doc = {"apiVersion": "v", "kind": "Workloads", "namespaces": {"a": [
        ...     {"name": "p0", "arrival": 0}, {"name": "p1", "arrival": 1}]}}
        >>> prefix_document(doc, declarations_in_arrival_order(doc), 1)["namespaces"]
        {'a': [{'name': 'p0', 'arrival': 0}]}
    """
    namespaces: dict[str, list[Declaration]] = {}
    for namespace, declaration in ordered[:length]:
        namespaces.setdefault(namespace, []).append(declaration)
    header = {key: value for key, value in workloads.items() if key != "namespaces"}
    return {**header, "namespaces": namespaces}


def cluster_gpu_milli(infra: Mapping[str, object]) -> int:
    """GPU capacity of an Infrastructure document in milli-GPU, from `gpuDevices`.

    Example:
        >>> cluster_gpu_milli({"nodes": [{"name": "n", "gpuDevices": 8}, {"name": "c"}]})
        8000
    """
    nodes = infra["nodes"]
    if not isinstance(nodes, list):
        raise ValueError(f"infra `nodes` is a {type(nodes).__name__}, expected a list")
    return sum(int(node.get("gpuDevices", 0)) * MILLI for node in nodes)


def shortest_prefix_over_capacity(
    ordered: OrderedDeclarations, capacity_milli: int
) -> int:
    """The smallest prefix length whose GPU demand exceeds `capacity_milli`.

    No placement holds such a prefix, so it bounds the search from above. When the whole
    list fits the capacity, the result is `len(ordered) + 1`, a length no probe reaches.

    Example:
        >>> pods = [("a", {"requests": {"gpu": 1}})] * 3
        >>> shortest_prefix_over_capacity(pods, 1500)
        2
    """
    demand = 0
    for index, (_, declaration) in enumerate(ordered):
        demand += declaration_gpu_milli(declaration)
        if demand > capacity_milli:
            return index + 1
    return len(ordered) + 1


def longest_feasible_prefix(
    feasible_below: int, infeasible_at: int, probe: Callable[[int], bool]
) -> int:
    """Binary search for the longest feasible length in `[feasible_below, infeasible_at)`.

    `feasible_below` is a length known to be feasible, and `infeasible_at` a length known
    not to be. Each probed length is passed to `probe` exactly once.

    Example:
        >>> longest_feasible_prefix(0, 100, lambda length: length <= 41)
        41
    """
    if feasible_below >= infeasible_at:
        raise ValueError(
            f"bounds {feasible_below} and {infeasible_at}: expected lower < upper"
        )
    low, high = feasible_below, infeasible_at
    while high - low > 1:
        middle = (low + high) // 2
        if probe(middle):
            low = middle
        else:
            high = middle
    return low


def non_monotone_pairs(verdicts: Mapping[int, bool]) -> list[tuple[int, int]]:
    """Pairs (shorter, longer) where the shorter prefix failed and the longer one fit.

    Example:
        >>> non_monotone_pairs({10: True, 20: False, 30: True})
        [(20, 30)]
    """
    lengths = sorted(verdicts)
    return [
        (shorter, longer)
        for position, shorter in enumerate(lengths)
        for longer in lengths[position + 1 :]
        if not verdicts[shorter] and verdicts[longer]
    ]


class SolverRunner(Protocol):
    """Runs the solver once in `workdir` and returns its exit code, stdout, and stderr."""

    def run(self, arguments: Sequence[str], workdir: Path) -> tuple[int, str, str]: ...


class SubprocessSolverRunner:
    """Runs the `kuberina-engine` binary as a child process."""

    def __init__(self, binary: Path) -> None:
        self._binary = binary

    def run(self, arguments: Sequence[str], workdir: Path) -> tuple[int, str, str]:
        completed = subprocess.run(
            [str(self._binary), *arguments],
            cwd=workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr


class PrefixSolver:
    """Solves prefixes, keeps each run's output in its own directory, and logs JSON lines.

    Example:
        solver = PrefixSolver(workloads, Path("infra.yaml"), Path("out"), SubprocessSolverRunner(bin))
        solver.solve(7775, PHASE1_ONLY).feasible
    """

    def __init__(
        self, workloads: LoadedWorkloads, infra: Path, out: Path, runner: SolverRunner
    ) -> None:
        self._workloads = workloads
        self._ordered = declarations_in_arrival_order(workloads)
        self._infra = infra.resolve()
        self._out = out
        self._runner = runner
        self.outcomes: dict[tuple[int, str], SolveOutcome] = {}

    @property
    def ordered(self) -> OrderedDeclarations:
        """The declarations in `arrival` order, which prefixes cut."""
        return self._ordered

    def solve(self, length: int, config: SolveConfig) -> SolveOutcome:
        """Solve the prefix of `length` Pods under `config`, once per pair."""
        key = (length, config.name)
        if key not in self.outcomes:
            self.outcomes[key] = self._run(length, config)
            self._append_log(self.outcomes[key])
        return self.outcomes[key]

    def _run(self, length: int, config: SolveConfig) -> SolveOutcome:
        workdir = self._out / f"{length:05d}-{config.name}"
        workdir.mkdir(parents=True, exist_ok=True)
        workloads_path = workdir / "workloads.yaml"
        document = prefix_document(self._workloads, self._ordered, length)
        write_yaml_document(
            document, workloads_path, f"Arrival prefix of {length} Pods (X-7)"
        )
        arguments = [
            "--infra",
            str(self._infra),
            "--workloads",
            str(workloads_path),
            "--out",
            str(workdir / "blueprint.yaml"),
            *config.flags,
        ]
        started = time.perf_counter()
        exit_code, stdout, stderr = self._runner.run(arguments, workdir)
        wall = time.perf_counter() - started
        (workdir / "console.txt").write_text(stdout, encoding="utf-8")
        (workdir / "stderr.txt").write_text(stderr, encoding="utf-8")
        return _outcome(length, config, exit_code, wall, stdout, stderr)

    def _append_log(self, outcome: SolveOutcome) -> None:
        with (self._out / "probes.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(asdict(outcome)) + "\n")


def _outcome(
    length: int,
    config: SolveConfig,
    exit_code: int,
    wall: float,
    stdout: str,
    stderr: str,
) -> SolveOutcome:
    return SolveOutcome(
        length=length,
        config=config.name,
        feasible=_read_verdict(length, exit_code, stdout, stderr),
        exit_code=exit_code,
        wall_seconds=round(wall, 2),
        seed_fitness=_seed_fitness(stderr),
        ga_summary=_last_line_starting(stderr, "Phase 2 (GA):"),
    )


def _read_verdict(length: int, exit_code: int, stdout: str, stderr: str) -> bool:
    # WHY the markers: the solver also exits 1 when it cannot read its input.
    if exit_code == 0 and FEASIBLE_MARKER in stdout:
        return True
    if exit_code == 1 and INFEASIBLE_MARKER in stdout:
        return False
    raise RuntimeError(
        f"prefix {length}: exit code {exit_code} with no verdict marker; expected 0 with "
        f"{FEASIBLE_MARKER!r} or 1 with {INFEASIBLE_MARKER!r}. stderr ends: {stderr[-400:]!r}"
    )


def _seed_fitness(stderr: str) -> float | None:
    found = re.search(r"Phase 1 \(FFD\): seed fitness = ([\d.]+)", stderr)
    return float(found.group(1)) if found else None


def _last_line_starting(text: str, prefix: str) -> str | None:
    lines = [
        line.strip() for line in text.splitlines() if line.strip().startswith(prefix)
    ]
    return lines[-1] if lines else None


def probe_recording(
    solver: PrefixSolver, drives: SolveConfig, recorded: Sequence[SolveConfig]
) -> Callable[[int], bool]:
    """A probe that solves under every `recorded` config, then answers with `drives`.

    Example:
        probe = probe_recording(solver, PHASE1_WITH_GA, [PHASE1_ONLY])
        longest_feasible_prefix(0, upper, probe)
    """

    def probe(length: int) -> bool:
        for config in recorded:
            solver.solve(length, config)
        return solver.solve(length, drives).feasible

    return probe


def verdicts_of(solver: PrefixSolver, config: SolveConfig) -> dict[int, bool]:
    """Every probed length's verdict under `config`."""
    return {
        length: outcome.feasible
        for (length, name), outcome in solver.outcomes.items()
        if name == config.name
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Phase-1 search, then the GA search, and print one JSON summary."""
    arguments = _parse_arguments(argv)
    workloads = read_yaml_document(arguments.workloads)
    infra_document = read_yaml_document(arguments.infra)
    arguments.out.mkdir(parents=True, exist_ok=True)
    runner = SubprocessSolverRunner(arguments.solver.resolve())
    solver = PrefixSolver(workloads, arguments.infra, arguments.out, runner)  # type: ignore[arg-type]
    upper = shortest_prefix_over_capacity(
        solver.ordered, cluster_gpu_milli(infra_document)
    )
    summary = {"upper_bound_by_gpu_capacity": upper}
    for config, recorded in ((PHASE1_ONLY, ()), (PHASE1_WITH_GA, (PHASE1_ONLY,))):
        boundary = longest_feasible_prefix(
            0, upper, probe_recording(solver, config, recorded)
        )
        summary[f"boundary_{config.name}"] = boundary
    for config in (PHASE1_ONLY, PHASE1_WITH_GA):
        summary[f"non_monotone_{config.name}"] = non_monotone_pairs(
            verdicts_of(solver, config)
        )
    print(json.dumps(summary))
    return 0


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--infra", type=Path, required=True)
    parser.add_argument("--workloads", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
