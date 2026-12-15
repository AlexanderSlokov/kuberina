"""Build all four publication vector figures (PDF and SVG) for Kuberina Paper v2."""

from pathlib import Path

from fig_alibaba import build_consolidation_figure, build_overload_figure
from fig_pipeline import build_pipeline_figure
from fig_stranding import build_gpu_stranding_figure


def build_all_paper_figures(repo_root: Path) -> list[Path]:
    """Generate Figures 1 through 4 in both PDF and SVG formats.

    Example:
        written = build_all_paper_figures(Path("."))
    """
    figures_dir = repo_root / "docs" / "references" / "paper" / "figures"
    exp2_dir = repo_root / "docs" / "plans" / "benchmarks" / "alibaba-gpu-v2023" / "exp2-overload"
    pairs = [
        build_pipeline_figure(figures_dir),
        build_gpu_stranding_figure(figures_dir),
        build_consolidation_figure(figures_dir),
        build_overload_figure(exp2_dir, figures_dir),
    ]
    return [path for pair in pairs for path in pair]


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[3]
    generated = build_all_paper_figures(root)
    for artifact in generated:
        print(f"Generated {artifact.relative_to(root)}")
