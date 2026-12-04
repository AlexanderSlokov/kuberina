"""Generate the simulator's pod arrival sequence via `alibaba-tune-sequence` (backlog X-11).

Thin Python interface around the Go `alibaba-tune-sequence` binary so Python benchmark
drivers never reimplement Go's `math/rand` PRNG. Always passes `GODEBUG=randseednop=0`
to match the legacy Go 1.15 seeding in `hkust-adsl/kubernetes-scheduler-simulator`.
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
from pathlib import Path

from alibaba.simulator_log import ArrivalRecord

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = REPO_ROOT / "bin" / "alibaba-tune-sequence"


def generate_tuned_records(
    nodes_csv: Path,
    pods_csv: Path,
    seed: int,
    binary: Path = DEFAULT_BINARY,
) -> list[ArrivalRecord]:
    """Run `alibaba-tune-sequence` and parse its CSV stdout into `ArrivalRecord` items.

    Example:
        records = generate_tuned_records(Path("nodes.csv"), Path("pods.csv"), seed=42)
    """
    if not binary.is_file():
        raise FileNotFoundError(
            f"missing binary {binary}; expected `make forge-build` output"
        )
    stdout = _invoke_binary(binary, nodes_csv, pods_csv, seed)
    return parse_tuned_csv(stdout)


def parse_tuned_csv(csv_text: str) -> list[ArrivalRecord]:
    """Convert CSV lines (`index,pod,arrived_gpu_milli`) into `ArrivalRecord` items.

    Example:
        >>> parse_tuned_csv("index,pod,arrived_gpu_milli\\n0,paib-gpu/p1,400\\n")
        [ArrivalRecord(index=0, pod='paib-gpu/p1', node=None, arrived_gpu_milli=400)]
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    return [
        ArrivalRecord(
            index=int(row["index"]),
            pod=row["pod"],
            node=None,
            arrived_gpu_milli=int(row["arrived_gpu_milli"]),
        )
        for row in reader
    ]


def _invoke_binary(binary: Path, nodes_csv: Path, pods_csv: Path, seed: int) -> str:
    env = dict(os.environ)
    existing = env.get("GODEBUG", "")
    env["GODEBUG"] = f"{existing},randseednop=0".lstrip(",")
    command = [
        str(binary),
        "--nodes",
        str(nodes_csv),
        "--pods",
        str(pods_csv),
        "--seed",
        str(seed),
    ]
    completed = subprocess.run(
        command, capture_output=True, text=True, env=env, check=False
    )
    if completed.returncode != 0:
        raise ValueError(
            f"alibaba-tune-sequence failed (exit {completed.returncode}): {completed.stderr.strip()}"
        )
    return completed.stdout
