"""Tests for the E1 and E2 figures of each policy and blueprint."""

import io
import json

import pytest

from alibaba.rejection_metrics import (
    SequenceEntry,
    blueprint_outcome,
    main,
    outcome_of,
    policy_outcomes,
    read_sequence,
)

SEQUENCE_CSV = (
    "arrival_index,pod,source_pod,cpu_milli,memory_mib,gpu_milli,node_FGD,node_BestFit\n"
    "0,paib-gpu/p0-0,p0,1000,100,1000,n1,n1\n"
    "1,paib-gpu/p1-0,p1,1000,100,500,n2,\n"
    "2,paib-gpu/p2-0,p2,1000,100,1000,,n2\n"
)


def _entries() -> list[SequenceEntry]:
    return read_sequence(io.StringIO(SEQUENCE_CSV))


def test_sequence_keeps_policy_columns_by_name():
    assert _entries()[1].nodes == {"FGD": "n2", "BestFit": ""}


def test_first_rejection_counts_the_rejected_pod_as_arrived():
    outcomes = policy_outcomes(_entries(), capacity_milli=2000)
    assert outcomes["BestFit"].first_rejection == 1
    assert outcomes["BestFit"].arrived_gpu_percent_at_first_rejection == 75.0


def test_allocation_sums_only_placed_pods():
    outcomes = policy_outcomes(_entries(), capacity_milli=2000)
    assert outcomes["FGD"].gpu_allocation_percent == 75.0
    assert outcomes["FGD"].rejected == 1


def test_policy_without_rejection_has_no_first_rejection():
    outcome = outcome_of(_entries(), lambda entry: True, 4000)
    assert outcome.first_rejection is None
    assert outcome.arrived_gpu_percent_at_first_rejection is None


def test_blueprint_reads_its_unplaced_list():
    outcome = blueprint_outcome(_entries(), {"unplaced": ["paib-gpu/p2-0"]}, 2000)
    assert (outcome.first_rejection, outcome.gpu_allocation_percent) == (2, 75.0)


def test_blueprint_with_malformed_unplaced_names_its_type():
    with pytest.raises(ValueError, match=r"is a str, expected a list"):
        blueprint_outcome(_entries(), {"unplaced": "paib-gpu/p2-0"}, 2000)


def test_main_prints_policies_and_blueprints(tmp_path, capsys):
    (tmp_path / "sequence.csv").write_text(SEQUENCE_CSV)
    (tmp_path / "infra.yaml").write_text("nodes:\n- {name: n1, gpuDevices: 2}\n")
    (tmp_path / "walk.yaml").write_text("unplaced:\n- paib-gpu/p1-0\n")
    main(
        [
            "--sequence", str(tmp_path / "sequence.csv"),
            "--infra", str(tmp_path / "infra.yaml"),
            "--blueprint", f"walk={tmp_path / 'walk.yaml'}",
        ]
    )  # fmt: skip
    printed = json.loads(capsys.readouterr().out)
    assert printed["walk"]["first_rejection"] == 1
    assert set(printed) == {"FGD", "BestFit", "walk"}
