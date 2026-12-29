"""Figure 1: Offline pre-deployment toolchain (`kuberina` Go CLI and `kuberina-engine` Rust core)."""

from dataclasses import dataclass
from pathlib import Path
from matplotlib.axes import Axes
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
import matplotlib.pyplot as plt

from plot_theme import AcademicPalette, apply_publication_rcparams, export_dual_vector


@dataclass(frozen=True)
class PipelineStageBox:
    """Coordinates and copy for one block in the toolchain diagram."""

    x_left: float
    y_bottom: float
    width: float
    height: float
    title: str
    subtitle: str
    fill_color: str
    edge_color: str
    title_color: str = "#0F172A"


def build_pipeline_figure(output_dir: Path) -> tuple[Path, Path]:
    """Render Figure 1 (architecture pipeline) as vector PDF and SVG.

    Example:
        build_pipeline_figure(Path("docs/references/paper/figures"))
    """
    palette = apply_publication_rcparams()
    fig, ax = plt.subplots(figsize=(8.6, 2.55))
    ax.set_xlim(0.0, 12.2)
    ax.set_ylim(0.0, 3.35)
    ax.axis("off")
    _draw_offline_boundary(ax, palette)
    _draw_all_stages(ax, palette)
    _draw_stage_connectors(ax, palette)
    return export_dual_vector(fig, output_dir, "fig1_pipeline")


def _draw_offline_boundary(ax: Axes, palette: AcademicPalette) -> None:
    boundary = FancyBboxPatch(
        (0.14, 0.16),
        11.92,
        3.02,
        boxstyle="round,pad=0.06,rounding_size=0.12",
        facecolor="#F8FAFC",
        edgecolor=palette.slate,
        linestyle="--",
        linewidth=1.0,
    )
    ax.add_patch(boundary)
    ax.text(
        6.10,
        2.96,
        "Offline Pre-Deployment Boundary (Zero Live kube-apiserver Connection)",
        ha="center",
        va="center",
        fontsize=8.6,
        fontweight="bold",
        color=palette.navy,
    )


def _draw_all_stages(ax: Axes, palette: AcademicPalette) -> None:
    boxes = [
        PipelineStageBox(
            0.34,
            1.32,
            1.86,
            1.28,
            "Raw K8s YAML",
            "Nodes, Pods,\nDaemonSets, Helm",
            "#FFFFFF",
            palette.border,
        ),
        PipelineStageBox(
            2.62,
            1.32,
            2.02,
            1.28,
            "kuberina convert",
            "Go CLI:\nUnit & Label Norm.",
            "#E0F2FE",
            palette.teal,
            palette.navy,
        ),
        PipelineStageBox(
            5.22,
            1.32,
            2.16,
            1.28,
            "kuberina-engine",
            "Rust Engine (via solve):\nPh0 -> FFD/BFD -> GA",
            "#DBEAFE",
            palette.navy,
            palette.navy,
        ),
        PipelineStageBox(
            7.92,
            1.32,
            2.06,
            1.28,
            "kuberina render",
            "Go CLI:\nInject nodeAffinity",
            "#E0F2FE",
            palette.teal,
            palette.navy,
        ),
        PipelineStageBox(
            10.28,
            1.32,
            1.58,
            1.28,
            "Pinned YAML",
            "Git PR Review &\nkubectl apply",
            "#ECFDF5",
            palette.emerald,
            "#064E3B",
        ),
        PipelineStageBox(
            2.70,
            0.28,
            6.80,
            0.66,
            "kuberina check (Independent Go Verifier)",
            "Zero shared engine code: checks 8D capacity, exact GPU cards & selectors",
            "#FEF3C7",
            palette.amber,
            "#7C2D12",
        ),
    ]
    for box in boxes:
        _render_stage_box(ax, box)


def _render_stage_box(ax: Axes, box: PipelineStageBox) -> None:
    patch = FancyBboxPatch(
        (box.x_left, box.y_bottom),
        box.width,
        box.height,
        boxstyle="round,pad=0.04,rounding_size=0.09",
        facecolor=box.fill_color,
        edgecolor=box.edge_color,
        linewidth=1.15,
    )
    ax.add_patch(patch)
    mid_x = box.x_left + box.width / 2.0
    ax.text(
        mid_x,
        box.y_bottom + box.height * 0.70,
        box.title,
        ha="center",
        va="center",
        fontsize=7.8,
        fontweight="bold",
        color=box.title_color,
    )
    ax.text(
        mid_x,
        box.y_bottom + box.height * 0.30,
        box.subtitle,
        ha="center",
        va="center",
        fontsize=6.9,
        color="#334155",
    )


def _draw_stage_connectors(ax: Axes, palette: AcademicPalette) -> None:
    arrows = [
        ((2.24, 1.96), (2.58, 1.96), "", 0.0),
        ((4.68, 1.96), (5.18, 1.96), "IR v1", 0.75),
        ((7.42, 1.96), (7.88, 1.96), "Blueprint", 0.75),
        ((10.02, 1.96), (10.24, 1.96), "", 0.0),
        ((6.30, 1.28), (6.30, 0.98), "audit", 0.0),
    ]
    for start_xy, end_xy, label, dy in arrows:
        arrow = FancyArrowPatch(
            start_xy,
            end_xy,
            arrowstyle="-|>",
            mutation_scale=10,
            linewidth=1.15,
            color=palette.navy,
        )
        ax.add_patch(arrow)
        if label == "audit":
            ax.text(
                6.62,
                1.13,
                label,
                ha="left",
                va="center",
                fontsize=6.9,
                fontweight="bold",
                color=palette.amber,
            )
        elif label:
            mx = (start_xy[0] + end_xy[0]) / 2.0
            ax.text(
                mx,
                start_xy[1] + dy,
                label,
                ha="center",
                va="center",
                fontsize=6.9,
                fontweight="bold",
                color=palette.amber,
            )
