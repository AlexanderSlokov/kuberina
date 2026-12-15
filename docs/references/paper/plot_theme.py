"""Shared Matplotlib typography, palette, and Dual-Vector (PDF + SVG) export."""

from dataclasses import dataclass
from pathlib import Path
from matplotlib.axes import Axes
from matplotlib.figure import Figure
import matplotlib.pyplot as plt


@dataclass(frozen=True)
class AcademicPalette:
    """Colorblind-safe Okabe-Ito inspired palette for academic figures."""

    navy: str = "#1B365D"
    teal: str = "#0072B2"
    amber: str = "#D55E00"
    emerald: str = "#009E73"
    slate: str = "#5C6773"
    crimson: str = "#CC3311"
    pale_fill: str = "#F3F6FA"
    border: str = "#CBD5E1"


def apply_publication_rcparams() -> AcademicPalette:
    """Configure Matplotlib rcParams for vector publication plots.

    Example:
        palette = apply_publication_rcparams()
    """
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 8.5,
            "axes.titlesize": 9.5,
            "axes.labelsize": 8.5,
            "xtick.labelsize": 8.0,
            "ytick.labelsize": 8.0,
            "legend.fontsize": 7.8,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
        }
    )
    return AcademicPalette()


def style_cartesian_axis(axis: Axes, grid_axis: str = "y") -> None:
    """Remove top/right spines and add a subtle grid to a Cartesian axis.

    Example:
        style_cartesian_axis(ax, grid_axis="both")
    """
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.spines["left"].set_color("#475569")
    axis.spines["bottom"].set_color("#475569")
    axis.grid(axis=grid_axis, linestyle="--", linewidth=0.55, alpha=0.45, color="#94A3B8")
    axis.set_axisbelow(True)


def export_dual_vector(figure: Figure, target_dir: Path, stem_name: str) -> tuple[Path, Path]:
    """Write a Matplotlib figure as both vector PDF and SVG files.

    Example:
        pdf_path, svg_path = export_dual_vector(fig, Path("figures"), "fig1_pipeline")
    """
    if not stem_name or "/" in stem_name:
        raise ValueError(
            f"Invalid figure stem {stem_name!r}; expected non-empty filename stem without '/'."
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = target_dir / f"{stem_name}.pdf"
    svg_path = target_dir / f"{stem_name}.svg"
    figure.savefig(pdf_path, bbox_inches="tight", pad_inches=0.05)
    figure.savefig(svg_path, bbox_inches="tight", pad_inches=0.05)
    plt.close(figure)
    return pdf_path, svg_path
