"""Verify `alibaba-tune-sequence` against the committed simulator logs of seeds 42 to 45."""

from pathlib import Path

import pytest

from alibaba.simulator_log import read_simulator_log
from alibaba.tuned_sequence import DEFAULT_BINARY, generate_tuned_records, parse_tuned_csv

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "bench" / "alibaba" / "data"
BENCH_DIR = REPO_ROOT / "docs" / "plans" / "benchmarks" / "alibaba-gpu-v2023"

SEED_LOGS = [
    (42, BENCH_DIR / "x1-seed42" / "06-FGD" / "simon.log.gz"),
    (43, BENCH_DIR / "x6-simulator" / "seed43" / "01-Random" / "simon.log.gz"),
    (44, BENCH_DIR / "x6-simulator" / "seed44" / "06-FGD" / "simon.log.gz"),
    (45, BENCH_DIR / "x6-simulator" / "seed45" / "06-FGD" / "simon.log.gz"),
]


def test_parse_tuned_csv_reads_index_pod_and_milli():
    rows = parse_tuned_csv("index,pod,arrived_gpu_milli\n0,paib-gpu/a,500\n1,paib-gpu/b,1500\n")
    assert [(r.index, r.pod, r.arrived_gpu_milli) for r in rows] == [
        (0, "paib-gpu/a", 500),
        (1, "paib-gpu/b", 1500),
    ]


@pytest.mark.skipif(
    not (
        DEFAULT_BINARY.is_file()
        and (DATA_DIR / "openb_node_list_gpu_node.csv").is_file()
        and (DATA_DIR / "openb_pod_list_default.csv").is_file()
    ),
    reason="requires built alibaba-tune-sequence binary and fetched Alibaba CSVs",
)
@pytest.mark.parametrize("seed,log_path", SEED_LOGS)
def test_generated_sequence_matches_every_logged_arrival(seed: int, log_path: Path):
    logged = read_simulator_log(log_path)
    generated = generate_tuned_records(
        DATA_DIR / "openb_node_list_gpu_node.csv",
        DATA_DIR / "openb_pod_list_default.csv",
        seed,
    )
    assert [(r.index, r.pod, r.arrived_gpu_milli) for r in generated] == [
        (r.index, r.pod, r.arrived_gpu_milli) for r in logged
    ]
