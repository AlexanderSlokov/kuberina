"""Unit tests for Kuberina Paper v2 trace data extraction and vector figure generation."""

from pathlib import Path

from build_figures import build_all_paper_figures
from plot_theme import apply_publication_rcparams, export_dual_vector
from trace_series import (
    load_heldout_ga_convergence,
    load_heldout_overload_points,
    recorded_consolidation_summary,
)
import matplotlib.pyplot as plt
import pytest


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_consolidation_summary_shapes() -> None:
    """Recorded consolidation table has four load tiers and positive freed servers."""
    summary = recorded_consolidation_summary()
    assert summary.loads_pct == (60, 70, 80, 90)
    assert len(summary.kuberina_nodes_mean) == 4
    assert all(kub < fgd for kub, fgd in zip(summary.kuberina_nodes_mean, summary.fgd_nodes_mean))


def test_heldout_overload_points_match_nine_seeds() -> None:
    """Summary loader extracts strictly the nine held-out test seeds 43 through 51."""
    exp2_dir = (
        _repo_root() / "docs" / "plans" / "benchmarks" / "alibaba-gpu-v2023" / "exp2-overload"
    )
    points = load_heldout_overload_points(exp2_dir)
    assert [pt.seed_id for pt in points] == list(range(43, 52))
    assert all(pt.fgd_pct < pt.phase1_pct < pt.phase1_ga_pct for pt in points)


def test_heldout_ga_convergence_endpoints() -> None:
    """GA trajectory begins near 97.45% and reaches 99.28% at generation 1,000."""
    exp2_dir = (
        _repo_root() / "docs" / "plans" / "benchmarks" / "alibaba-gpu-v2023" / "exp2-overload"
    )
    trajectory = load_heldout_ga_convergence(exp2_dir)
    assert trajectory.generations[0] == 0
    assert trajectory.generations[-1] == 1000
    assert 97.3 < trajectory.mean_pct[0] < 97.7
    assert abs(trajectory.mean_pct[-1] - 99.2833) < 0.01


def test_export_dual_vector_rejects_bad_stem(tmp_path: Path) -> None:
    """Exporter raises an informative ValueError when stem contains path separators."""
    apply_publication_rcparams()
    fig, _ = plt.subplots(figsize=(2, 1))
    with pytest.raises(ValueError, match="expected non-empty filename stem"):
        export_dual_vector(fig, tmp_path, "nested/bad")
    plt.close(fig)


def test_build_all_paper_figures_writes_eight_files(tmp_path: Path) -> None:
    """Full figure pipeline generates four PDF and four SVG non-empty vector artifacts."""
    written = build_all_paper_figures(_repo_root())
    assert len(written) == 8
    assert all(path.is_file() and path.stat().st_size > 1000 for path in written)
