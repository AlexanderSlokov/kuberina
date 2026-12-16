"""Figures 3 and 4: Alibaba GPU trace server consolidation and 130% overload results."""

from pathlib import Path
from matplotlib.axes import Axes
import matplotlib.pyplot as plt

from plot_theme import (
    AcademicPalette,
    apply_publication_rcparams,
    export_dual_vector,
    style_cartesian_axis,
)
from trace_series import (
    ConsolidationSnapshotSummary,
    GaConvergenceTrajectory,
    SeedOverloadPoint,
    load_heldout_ga_convergence,
    load_heldout_overload_points,
    recorded_consolidation_summary,
)


def build_consolidation_figure(output_dir: Path) -> tuple[Path, Path]:
    """Render Figure 3 (Alibaba 60%-90% server consolidation and stranding) as PDF and SVG.

    Example:
        build_consolidation_figure(Path("docs/references/paper/figures"))
    """
    palette = apply_publication_rcparams()
    summary = recorded_consolidation_summary()
    fig, (ax_nodes, ax_strand) = plt.subplots(1, 2, figsize=(7.1, 2.55))
    _plot_active_servers_panel(ax_nodes, summary, palette)
    _plot_stranded_gpus_panel(ax_strand, summary, palette)
    fig.tight_layout(w_pad=1.8)
    return export_dual_vector(fig, output_dir, "fig3_alibaba_consolidation")


def _plot_active_servers_panel(
    ax: Axes, summary: ConsolidationSnapshotSummary, palette: AcademicPalette
) -> None:
    xs = list(range(len(summary.loads_pct)))
    w = 0.25
    ax.bar(
        [x - w for x in xs],
        summary.bestfit_nodes_mean,
        width=w,
        color="#94A3B8",
        label="Best-Fit (Online)",
    )
    ax.bar(
        xs,
        summary.fgd_nodes_mean,
        yerr=summary.fgd_nodes_sd,
        width=w,
        color=palette.amber,
        capsize=2.5,
        label="FGD (Online)",
    )
    ax.bar(
        [x + w for x in xs],
        summary.kuberina_nodes_mean,
        yerr=summary.kuberina_nodes_sd,
        width=w,
        color=palette.navy,
        capsize=2.5,
        label="Kuberina Ph1 (Offline)",
    )
    ax.axhline(
        1213, color=palette.slate, linestyle=":", linewidth=1.0, label="Cluster total (1,213)"
    )
    _annotate_freed_servers(ax, xs, summary, w, palette)
    ax.set_xticks(xs, [f"{ld}%" for ld in summary.loads_pct])
    ax.set_ylim(0, 1360)
    ax.set_xlabel("Arrived GPU demand (% of 6,212 GPUs)")
    ax.set_ylabel("Active physical GPU servers")
    ax.set_title("(a) Active GPU servers (100% Pods placed)", fontsize=8.8, fontweight="bold")
    style_cartesian_axis(ax, grid_axis="y")
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.92, fontsize=6.9)


def _annotate_freed_servers(
    ax: Axes,
    xs: list[int],
    summary: ConsolidationSnapshotSummary,
    bar_w: float,
    palette: AcademicPalette,
) -> None:
    for idx, x_pos in enumerate(xs):
        delta = summary.kuberina_nodes_mean[idx] - summary.fgd_nodes_mean[idx]
        y_pos = summary.kuberina_nodes_mean[idx] + 18.0
        ax.text(
            x_pos + bar_w + 0.03,
            y_pos,
            f"-{abs(delta) + 1e-9:.1f}",
            ha="center",
            va="bottom",
            fontsize=6.4,
            fontweight="bold",
            color=palette.navy,
        )


def _plot_stranded_gpus_panel(
    ax: Axes, summary: ConsolidationSnapshotSummary, palette: AcademicPalette
) -> None:
    loads = list(summary.loads_pct)
    ax.plot(
        loads,
        summary.bestfit_stranded_gpu,
        marker="s",
        linestyle="--",
        color="#64748B",
        linewidth=1.3,
        label="Best-Fit (Online)",
    )
    ax.plot(
        loads,
        summary.fgd_stranded_gpu,
        marker="o",
        color=palette.amber,
        linewidth=1.6,
        label="FGD (Online)",
    )
    ax.plot(
        loads,
        summary.kuberina_stranded_gpu,
        marker="D",
        color=palette.navy,
        linewidth=1.7,
        label="Kuberina Ph1 (Offline)",
    )
    ax.set_xticks(loads, [f"{ld}%" for ld in loads])
    ax.set_ylim(140, 360)
    ax.set_xlabel("Arrived GPU demand (% of 6,212 GPUs)")
    ax.set_ylabel("Partial-device stranded GPUs")
    ax.set_title("(b) Intra-node partial-device GPU stranding", fontsize=8.8, fontweight="bold")
    style_cartesian_axis(ax, grid_axis="both")
    ax.annotate(
        "-26.0 GPUs\nvs. FGD",
        xy=(90, 233.3),
        xytext=(80.5, 168.0),
        fontsize=7.0,
        fontweight="bold",
        color=palette.emerald,
        arrowprops={"arrowstyle": "->", "color": palette.emerald, "lw": 1.0},
    )
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.92, fontsize=6.9)


def build_overload_figure(exp2_dir: Path, output_dir: Path) -> tuple[Path, Path]:
    """Render Figure 4 (Alibaba 130% overload test set & GA convergence) as PDF and SVG.

    Example:
        build_overload_figure(Path("docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload"), Path("figures"))
    """
    palette = apply_publication_rcparams()
    points = load_heldout_overload_points(exp2_dir)
    curve = load_heldout_ga_convergence(exp2_dir)
    fig, (ax_bars, ax_conv) = plt.subplots(
        1, 2, figsize=(7.1, 2.55), gridspec_kw={"width_ratios": [1.0, 1.18]}
    )
    _plot_heldout_comparison(ax_bars, points, palette)
    _plot_ga_convergence(ax_conv, curve, palette)
    fig.tight_layout(w_pad=1.8)
    return export_dual_vector(fig, output_dir, "fig4_alibaba_overload")


def _plot_heldout_comparison(
    ax: Axes, points: list[SeedOverloadPoint], palette: AcademicPalette
) -> None:
    labels = ["FGD\n(Online)", "Kuberina\nPh1 (0.61 s)", "Kuberina\nPh1 + GA"]
    means = [95.40, 97.45, 99.28]
    sds = [0.08, 0.12, 0.04]
    colors = [palette.amber, palette.teal, palette.navy]
    ax.bar([0, 1, 2], means, yerr=sds, width=0.52, color=colors, capsize=3.5, alpha=0.90)
    _overlay_seed_dots(ax, points)
    ax.axhline(100.0, color=palette.slate, linestyle=":", linewidth=1.0)
    ax.set_xticks([0, 1, 2], labels)
    ax.set_ylim(94.0, 100.45)
    ax.set_ylabel("Cluster GPUs allocated (% of 6,212)")
    ax.set_title("(a) Held-out test seeds 43-51 (n = 9)", fontsize=8.8, fontweight="bold")
    style_cartesian_axis(ax, grid_axis="y")
    for idx, val in enumerate(means):
        ax.text(
            idx,
            val + 0.22,
            f"{val:.2f}%",
            ha="center",
            fontsize=7.4,
            fontweight="bold",
            color=colors[idx],
        )


def _overlay_seed_dots(ax: Axes, points: list[SeedOverloadPoint]) -> None:
    offsets = [-0.12, -0.09, -0.06, -0.03, 0.0, 0.03, 0.06, 0.09, 0.12]
    for idx, pt in enumerate(points):
        dx = offsets[idx % len(offsets)]
        ax.scatter(
            [0 + dx, 1 + dx, 2 + dx],
            [pt.fgd_pct, pt.phase1_pct, pt.phase1_ga_pct],
            s=11,
            color="#0F172A",
            alpha=0.55,
            zorder=4,
        )


def _plot_ga_convergence(
    ax: Axes, curve: GaConvergenceTrajectory, palette: AcademicPalette
) -> None:
    ax.fill_between(
        curve.generations,
        curve.min_pct,
        curve.max_pct,
        color=palette.teal,
        alpha=0.22,
        label="Seeds 43-51 min-max band",
    )
    ax.plot(
        curve.generations,
        curve.mean_pct,
        color=palette.navy,
        linewidth=1.8,
        label="Kuberina Ph2 GA mean (n = 9)",
    )
    ax.axhline(
        97.45, color=palette.teal, linestyle="--", linewidth=1.1, label="Phase 1 BFD seed (97.45%)"
    )
    ax.axhline(
        95.40,
        color=palette.amber,
        linestyle="-.",
        linewidth=1.2,
        label="Online FGD baseline (95.40%)",
    )
    ax.axhline(100.0, color=palette.slate, linestyle=":", linewidth=1.0)
    ax.set_xlim(0, 1000)
    ax.set_ylim(95.0, 100.3)
    ax.set_xlabel("Phase 2 GA generation")
    ax.set_ylabel("Cluster GPUs allocated (%)")
    ax.set_title("(b) Overload GA trajectory (130% demand)", fontsize=8.8, fontweight="bold")
    style_cartesian_axis(ax, grid_axis="both")
    ax.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.93, fontsize=6.7)
