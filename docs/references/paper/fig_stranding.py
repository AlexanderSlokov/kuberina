"""Figure 2: Per-device fractional GPU stranding and CPU-blocker trade eviction."""

from pathlib import Path
from matplotlib.axes import Axes
from matplotlib.patches import FancyBboxPatch, Rectangle
import matplotlib.pyplot as plt

from plot_theme import (
    AcademicPalette,
    apply_publication_rcparams,
    export_dual_vector,
    style_cartesian_axis,
)


def build_gpu_stranding_figure(output_dir: Path) -> tuple[Path, Path]:
    """Render Figure 2 (per-device GPU stranding & CPU-blocker trade) as PDF and SVG.

    Example:
        build_gpu_stranding_figure(Path("docs/references/paper/figures"))
    """
    palette = apply_publication_rcparams()
    fig, (ax_cards, ax_trade) = plt.subplots(
        1, 2, figsize=(7.6, 2.75), gridspec_kw={"width_ratios": [1.12, 1.05]}
    )
    _draw_eight_card_panel(ax_cards, palette)
    _draw_cpu_blocker_panel(ax_trade, palette)
    fig.tight_layout(w_pad=1.8)
    return export_dual_vector(fig, output_dir, "fig2_gpu_stranding")


def _draw_eight_card_panel(ax: Axes, palette: AcademicPalette) -> None:
    cards = [f"GPU {idx}" for idx in range(8)]
    used_milli = [600] * 8
    free_milli = [400] * 8
    ax.bar(cards, used_milli, color=palette.navy, width=0.60, label="Allocated (600 mGPU)")
    ax.bar(
        cards,
        free_milli,
        bottom=used_milli,
        color="#CBD5E1",
        edgecolor=palette.slate,
        hatch="//",
        width=0.60,
        label="Stranded free (400 mGPU)",
    )
    ax.axhline(500, color=palette.crimson, linestyle="--", linewidth=1.15)
    ax.set_ylim(0, 1420)
    ax.set_ylabel("Per-card capacity (mGPU)")
    ax.set_title(
        "(a) Aggregate 3.2 GPUs free, yet 500 mGPU Pod fails", fontsize=8.6, fontweight="bold"
    )
    ax.tick_params(axis="x", rotation=25)
    style_cartesian_axis(ax, grid_axis="y")
    ax.legend(
        loc="upper center", ncol=2, frameon=True, facecolor="white", framealpha=0.95, fontsize=6.8
    )
    ax.text(
        3.5,
        1065,
        "Total free = 3,200 mGPU, max/card = 400 < 500 mGPU",
        ha="center",
        fontsize=6.9,
        color=palette.crimson,
        fontweight="bold",
    )


def _draw_cpu_blocker_panel(ax: Axes, palette: AcademicPalette) -> None:
    ax.set_xlim(0.0, 10.0)
    ax.set_ylim(0.0, 5.4)
    ax.axis("off")
    ax.set_title("(b) Phase 2 CPU-blocker trade operator", fontsize=8.6, fontweight="bold")
    _draw_server_bar(
        ax,
        3.55,
        "Before trade:",
        0.96,
        0.50,
        palette.crimson,
        palette.slate,
        "CPU-only Pod blocks 2 idle GPUs",
    )
    _draw_server_bar(
        ax,
        0.30,
        "After trade:",
        0.88,
        1.00,
        palette.teal,
        palette.emerald,
        "4/4 GPUs allocated (100% GPU)",
    )
    ax.annotate(
        "",
        xy=(5.0, 1.88),
        xytext=(5.0, 3.38),
        arrowprops={"arrowstyle": "-|>", "color": palette.amber, "lw": 1.4},
    )
    ax.text(
        5.0,
        2.63,
        "Evict zero-GPU CPU blocker\n& refill with high-GPU Pods",
        ha="center",
        va="center",
        fontsize=7.0,
        fontweight="bold",
        color=palette.amber,
        bbox={
            "boxstyle": "round,pad=0.22",
            "facecolor": "#FFFBEB",
            "edgecolor": palette.amber,
            "lw": 0.8,
        },
    )


def _draw_server_bar(
    ax: Axes,
    y0: float,
    heading: str,
    cpu_fill: float,
    gpu_fill: float,
    cpu_color: str,
    gpu_color: str,
    badge: str,
) -> None:
    frame = FancyBboxPatch(
        (0.15, y0),
        9.7,
        1.48,
        boxstyle="round,pad=0.04,rounding_size=0.08",
        facecolor="#F8FAFC",
        edgecolor="#94A3B8",
        linewidth=0.9,
    )
    ax.add_patch(frame)
    ax.text(0.40, y0 + 1.22, heading, fontsize=7.2, fontweight="bold", color="#0F172A")
    ax.text(9.60, y0 + 1.22, badge, fontsize=6.8, fontweight="bold", ha="right", color=gpu_color)
    _draw_meter_row(ax, 0.40, y0 + 0.68, "Host CPU", cpu_fill, cpu_color)
    _draw_meter_row(ax, 0.40, y0 + 0.20, "4x GPUs", gpu_fill, gpu_color)


def _draw_meter_row(
    ax: Axes, x0: float, y0: float, label: str, ratio: float, fill_hex: str
) -> None:
    ax.text(x0, y0 + 0.14, label, fontsize=6.9, va="center", color="#334155")
    ax.add_patch(
        Rectangle(
            (x0 + 1.65, y0), 6.45, 0.28, facecolor="#E2E8F0", edgecolor="#64748B", linewidth=0.6
        )
    )
    ax.add_patch(
        Rectangle((x0 + 1.65, y0), 6.45 * ratio, 0.28, facecolor=fill_hex, edgecolor="none")
    )
    ax.text(
        x0 + 8.30,
        y0 + 0.14,
        f"{int(round(ratio * 100))}%",
        fontsize=6.9,
        va="center",
        fontweight="bold",
        color="#0F172A",
    )
