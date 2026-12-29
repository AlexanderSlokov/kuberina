"""Parametric SVG and PNG brand asset generator for Kuberina and Naughtian Kuberina.

Every geometric mark is generated from exact mathematical coordinates on a 64x64 viewBox
so humans and AI agents can adjust grid parameters, seam widths, or color palettes in one
place and regenerate all SVG and PNG variants deterministically.

Usage:
    uv run --with resvg-py python docs/assets/brand/build_brand.py --concept bow
    uv run --with resvg-py python docs/assets/brand/build_brand.py --concept k
    uv run --with resvg-py python docs/assets/brand/build_brand.py --preview-dir /tmp/preview
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

Point = tuple[float, float]


@dataclass(frozen=True)
class BrandPalette:
    """Flat three-tone facet palette and wordmark inks for one color theme."""

    name: str
    facet_light: str
    facet_mid: str
    facet_dark: str
    wordmark: str
    eyebrow: str
    badge_bg: str | None = None
    badge_border: str | None = None


PALETTES: dict[str, BrandPalette] = {
    "light": BrandPalette(
        name="light",
        facet_light="#38BDF8",  # Electric Cyan (top / leading face)
        facet_mid="#0284C7",    # Ocean Blue (primary face)
        facet_dark="#0F2942",   # Deep Ocean Navy (keel / shadow face)
        wordmark="#0F172A",
        eyebrow="#475569",
        badge_bg="#F8FAFC",
        badge_border="#CBD5E1",
    ),
    "dark": BrandPalette(
        name="dark",
        facet_light="#7DD3FC",  # Bright Sky Cyan (pops on #0F172A)
        facet_mid="#38BDF8",    # Electric Cyan
        facet_dark="#0369A1",   # Lifted Ocean Navy (high contrast on dark bg)
        wordmark="#F8FAFC",
        eyebrow="#94A3B8",
        badge_bg="#0F172A",
        badge_border="#1E293B",
    ),
    "mono-dark": BrandPalette(
        name="mono-dark",
        facet_light="#0F172A",
        facet_mid="#0F172A",
        facet_dark="#0F172A",
        wordmark="#0F172A",
        eyebrow="#0F172A",
        badge_bg="#FFFFFF",
        badge_border="#0F172A",
    ),
    "mono-light": BrandPalette(
        name="mono-light",
        facet_light="#FFFFFF",
        facet_mid="#FFFFFF",
        facet_dark="#FFFFFF",
        wordmark="#FFFFFF",
        eyebrow="#FFFFFF",
        badge_bg="#0F172A",
        badge_border="#FFFFFF",
    ),
}

FONT_STACK = "'Space Grotesk', 'Inter', 'Ubuntu Sans', 'DejaVu Sans', system-ui, -apple-system, sans-serif"


@dataclass(frozen=True)
class Facet:
    """One flat geometric polygon belonging to a brand mark."""

    label: str
    points: tuple[Point, ...]
    tone: str  # "light", "mid", or "dark"


def _fmt_points(points: Sequence[Point]) -> str:
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in points)


def _tone_color(palette: BrandPalette, tone: str) -> str:
    if tone == "light":
        return palette.facet_light
    if tone == "mid":
        return palette.facet_mid
    if tone == "dark":
        return palette.facet_dark
    raise ValueError(f"unknown facet tone {tone!r}; expected 'light', 'mid', or 'dark'")


def build_bow_facets() -> tuple[Facet, ...]:
    """Concept A: Stowage Bow — isometric container blocks cradled inside a sharp vessel prow.

    Constructed on a strict 30-degree isometric grid inside a 64x64 viewBox.
    Five bold flat polygons with progressive hull flare (+3.5px per tier) and uniform
    negative-space seams stay crisp from 16px favicon to banner scale.
    """
    cx = 32.0
    slope = math.tan(math.radians(30.0))  # 0.57735027
    gap_x = 1.75
    seam = 3.2

    # Top-center crown container (isometric diamond cap, spanning x = 13.5..50.5).
    top_y = 6.0
    top_w = 18.5
    top_dy = top_w * slope
    crown = (
        (cx, top_y),
        (cx + top_w, top_y + top_dy),
        (cx, top_y + 2 * top_dy),
        (cx - top_w, top_y + top_dy),
    )

    # Upper cargo tier (spanning x = 10.0..54.0, +3.5px wider than crown).
    tier1_x_outer = 10.0
    tier1_x_inner = cx - gap_x
    tier1_dx = tier1_x_inner - tier1_x_outer
    # Align inner top vertex exactly `seam` below the crown's lower vertex.
    tier1_y_inner_top = top_y + 2 * top_dy + seam
    tier1_y_outer_top = tier1_y_inner_top - tier1_dx * slope
    tier1_h = 11.2
    left_cargo = (
        (tier1_x_outer, tier1_y_outer_top),
        (tier1_x_inner, tier1_y_inner_top),
        (tier1_x_inner, tier1_y_inner_top + tier1_h),
        (tier1_x_outer, tier1_y_outer_top + tier1_h),
    )
    right_cargo = tuple((2 * cx - x, y) for x, y in left_cargo)

    # Lower hull prow (spanning x = 6.5..57.5, +3.5px flared bow strakes).
    hull_x_outer = 6.5
    hull_x_inner = cx - gap_x
    hull_dx = hull_x_inner - hull_x_outer
    hull_y_inner_top = tier1_y_inner_top + tier1_h + seam
    hull_y_outer_top = hull_y_inner_top - hull_dx * slope
    hull_h = 12.0
    left_hull = (
        (hull_x_outer, hull_y_outer_top),
        (hull_x_inner, hull_y_inner_top),
        (hull_x_inner, hull_y_inner_top + hull_h),
        (hull_x_outer, hull_y_outer_top + hull_h),
    )
    right_hull = tuple((2 * cx - x, y) for x, y in left_hull)

    return (
        Facet("crown-container", crown, "light"),
        Facet("left-cargo-tier", left_cargo, "mid"),
        Facet("right-cargo-tier", right_cargo, "light"),
        Facet("left-bow-hull", left_hull, "dark"),
        Facet("right-bow-hull", right_hull, "mid"),
    )


def build_k_facets() -> tuple[Facet, ...]:
    """Concept B: Stowage Monogram K — HashiCorp-style isometric container blocks forming 'K'.

    Four bold isometric parallelograms on a strict 30-degree grid inside a 64x64 viewBox:
    every edge is strictly vertical (90 deg) or +/-30 deg, with aligned top/bottom baselines
    and uniform negative-space seams.
    """
    slope = math.tan(math.radians(30.0))  # 0.57735027
    gap_x = 3.2
    seam = 3.2

    # Left vertical spine: x = 12..25.5 (width 13.5), exact +/-30 deg bevels.
    sx0, sx1 = 12.0, 25.5
    sdx = sx1 - sx0
    s_dy = sdx * slope  # 7.7942

    # Right wings: x = 28.7..52.0 (width 23.3), exact -30 deg upper arm & +30 deg lower leg.
    ax0 = sx1 + gap_x
    ax1 = 52.0
    adx = ax1 - ax0
    a_dy = adx * slope  # 13.4523
    wing_h = 12.8

    top_baseline = 6.5
    # Upper arm rises to exact top_baseline at ax1.
    ua_right_top = top_baseline
    ua_left_top = ua_right_top + a_dy
    upper_arm = (
        (ax0, ua_left_top),
        (ax1, ua_right_top),
        (ax1, ua_right_top + wing_h),
        (ax0, ua_left_top + wing_h),
    )

    # Lower leg begins exact `seam` below upper arm at ax0, descending at +30 deg.
    ll_left_top = ua_left_top + wing_h + seam
    ll_left_bot = ll_left_top + wing_h
    ll_right_top = ll_left_top + a_dy
    ll_right_bot = ll_left_bot + a_dy
    lower_leg = (
        (ax0, ll_left_top),
        (ax1, ll_right_top),
        (ax1, ll_right_bot),
        (ax0, ll_left_bot),
    )

    # Spine-top hits top_baseline at sx1; waist aligns optically with the K center.
    st_right_top = top_baseline
    st_left_top = st_right_top + s_dy
    st_h = 20.5
    spine_top = (
        (sx0, st_left_top),
        (sx1, st_right_top),
        (sx1, st_right_top + st_h),
        (sx0, st_left_top + st_h),
    )

    # Spine-bottom aligns its lowest corner with ll_right_bot (identical top & bottom baselines).
    sb_left_top = st_left_top + st_h + seam
    sb_right_top = st_right_top + st_h + seam
    sb_right_bot = ll_right_bot
    sb_left_bot = sb_right_bot - s_dy
    spine_bottom = (
        (sx0, sb_left_top),
        (sx1, sb_right_top),
        (sx1, sb_right_bot),
        (sx0, sb_left_bot),
    )

    raw = (
        Facet("k-spine-top", spine_top, "mid"),
        Facet("k-spine-bottom", spine_bottom, "dark"),
        Facet("k-upper-arm", upper_arm, "light"),
        Facet("k-lower-leg", lower_leg, "mid"),
    )
    return _center_facets(raw, target_cx=32.0, target_cy=32.0)


def _center_facets(facets: Sequence[Facet], target_cx: float, target_cy: float) -> tuple[Facet, ...]:
    xs = [pt[0] for f in facets for pt in f.points]
    ys = [pt[1] for f in facets for pt in f.points]
    dx = target_cx - (min(xs) + max(xs)) / 2.0
    dy = target_cy - (min(ys) + max(ys)) / 2.0
    return tuple(
        Facet(f.label, tuple((x + dx, y + dy) for x, y in f.points), f.tone)
        for f in facets
    )


def facets_for(concept: str) -> tuple[Facet, ...]:
    """Return the geometric facets for 'bow' or 'k'."""
    if concept == "bow":
        return _center_facets(build_bow_facets(), 32.0, 32.0)
    if concept == "k":
        return build_k_facets()
    raise ValueError(f"unknown concept {concept!r}; expected 'bow' or 'k'")


def render_facets_group(facets: Sequence[Facet], palette: BrandPalette, transform: str = "") -> str:
    """Render facet polygons into an SVG <g> element."""
    attr = f' transform="{transform}"' if transform else ""
    lines = [f'  <g id="kuberina-mark"{attr}>']
    for facet in facets:
        fill = _tone_color(palette, facet.tone)
        lines.append(
            f'    <polygon id="{facet.label}" points="{_fmt_points(facet.points)}" fill="{fill}" />'
        )
    lines.append("  </g>")
    return "\n".join(lines)


def render_icon_svg(concept: str, palette: BrandPalette) -> str:
    """Render the standalone 64x64 square icon SVG."""
    facets = facets_for(concept)
    body = render_facets_group(facets, palette)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" '
        f'role="img" aria-label="Kuberina">\n{body}\n</svg>\n'
    )


def render_lockup_svg(concept: str, palette: BrandPalette, include_naughtian: bool) -> str:
    """Render horizontal lockup SVG for 'Kuberina' or 'Naughtian Kuberina'."""
    facets = facets_for(concept)
    width = 250 if include_naughtian else 242
    height = 64
    mark = render_facets_group(facets, palette, transform="translate(-4, 4) scale(0.875)")
    if include_naughtian:
        text_block = (
            f'  <g id="wordmark" font-family="{FONT_STACK}">\n'
            f'    <text x="58" y="21" font-size="10.5" font-weight="600" letter-spacing="2.4" '
            f'fill="{palette.eyebrow}">NAUGHTIAN</text>\n'
            f'    <text x="57" y="50" font-size="33" font-weight="700" letter-spacing="-0.8" '
            f'fill="{palette.wordmark}">Kuberina</text>\n'
            f'  </g>'
        )
        aria = "Naughtian Kuberina"
    else:
        text_block = (
            f'  <g id="wordmark" font-family="{FONT_STACK}">\n'
            f'    <text x="57" y="44" font-size="34" font-weight="700" letter-spacing="-0.8" '
            f'fill="{palette.wordmark}">Kuberina</text>\n'
            f'  </g>'
        )
        aria = "Kuberina"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{aria}">\n'
        f'{mark}\n{text_block}\n</svg>\n'
    )


def render_naughtian_square_svg(concept: str, palette: BrandPalette) -> str:
    """Render a 128x128 square Naughtian Kuberina badge/avatar SVG."""
    facets = facets_for(concept)
    bg = palette.badge_bg or "#F8FAFC"
    border = palette.badge_border or "#CBD5E1"
    mark = render_facets_group(facets, palette, transform="translate(30, 14) scale(1.0625)")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128" '
        f'role="img" aria-label="Naughtian Kuberina">\n'
        f'  <rect x="2" y="2" width="124" height="124" rx="22" fill="{bg}" stroke="{border}" stroke-width="2" />\n'
        f'{mark}\n'
        f'  <g id="badge-wordmark" font-family="{FONT_STACK}" text-anchor="middle">\n'
        f'    <text x="64" y="96" font-size="8.5" font-weight="600" letter-spacing="2.2" '
        f'fill="{palette.eyebrow}">NAUGHTIAN</text>\n'
        f'    <text x="64" y="114" font-size="16" font-weight="700" letter-spacing="-0.4" '
        f'fill="{palette.wordmark}">Kuberina</text>\n'
        f'  </g>\n'
        f'</svg>\n'
    )


def render_png(svg_text: str, out_path: Path, width: int) -> None:
    """Rasterize svg_text to a transparent PNG at the given pixel width via cairosvg."""
    import cairosvg  # type: ignore[import-not-found]

    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(out_path), output_width=width)


def export_concept(concept: str, out_dir: Path, write_pngs: bool) -> list[Path]:
    """Export the complete SVG and optional PNG brand kit for one concept."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for theme_name, palette in PALETTES.items():
        assets = {
            f"kuberina-icon-{theme_name}.svg": render_icon_svg(concept, palette),
            f"kuberina-lockup-{theme_name}.svg": render_lockup_svg(concept, palette, False),
            f"naughtian-kuberina-lockup-{theme_name}.svg": render_lockup_svg(concept, palette, True),
            f"naughtian-kuberina-square-{theme_name}.svg": render_naughtian_square_svg(concept, palette),
        }
        for filename, svg in assets.items():
            path = out_dir / filename
            path.write_text(svg, encoding="utf-8")
            written.append(path)

    favicon = out_dir / "favicon.svg"
    favicon.write_text(render_icon_svg(concept, PALETTES["light"]), encoding="utf-8")
    written.append(favicon)

    if write_pngs:
        written.extend(_export_png_set(concept, out_dir))
    return written


def _export_png_set(concept: str, out_dir: Path) -> list[Path]:
    png_dir = out_dir / "png"
    png_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for theme_name in ("light", "dark"):
        palette = PALETTES[theme_name]
        icon_svg = render_icon_svg(concept, palette)
        sq_svg = render_naughtian_square_svg(concept, palette)
        for size in (512, 128, 32):
            p_icon = png_dir / f"kuberina-icon-{theme_name}-{size}.png"
            render_png(icon_svg, p_icon, size)
            written.append(p_icon)
            p_sq = png_dir / f"naughtian-kuberina-square-{theme_name}-{size}.png"
            render_png(sq_svg, p_sq, size)
            written.append(p_sq)
        lockup_k = render_lockup_svg(concept, palette, False)
        lockup_nk = render_lockup_svg(concept, palette, True)
        p_lk = png_dir / f"kuberina-lockup-{theme_name}-1024.png"
        render_png(lockup_k, p_lk, 1024)
        written.append(p_lk)
        p_lnk = png_dir / f"naughtian-kuberina-lockup-{theme_name}-1024.png"
        render_png(lockup_nk, p_lnk, 1024)
        written.append(p_lnk)
    return written


def build_comparison_sheet_svg() -> str:
    """Build a crisp side-by-side comparison sheet of Concept A (Bow) and Concept B (K)."""
    p_light = PALETTES["light"]
    p_dark = PALETTES["dark"]
    p_mono = PALETTES["mono-dark"]
    bow_l = render_facets_group(facets_for("bow"), p_light, "translate(55, 80) scale(2.0)")
    bow_d = render_facets_group(facets_for("bow"), p_dark, "translate(230, 80) scale(2.0)")
    bow_m = render_facets_group(facets_for("bow"), p_mono, "translate(405, 112) scale(1.0)")

    k_l = render_facets_group(facets_for("k"), p_light, "translate(605, 80) scale(2.0)")
    k_d = render_facets_group(facets_for("k"), p_dark, "translate(780, 80) scale(2.0)")
    k_m = render_facets_group(facets_for("k"), p_mono, "translate(955, 112) scale(1.0)")

    bow_lock_l = render_facets_group(facets_for("bow"), p_light, "translate(55, 260) scale(0.95)")
    k_lock_l = render_facets_group(facets_for("k"), p_light, "translate(605, 260) scale(0.95)")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 370" width="1100" height="370">
  <rect width="1100" height="370" fill="#F8FAFC" />
  <rect x="215" y="65" width="158" height="158" rx="18" fill="#0F172A" />
  <rect x="765" y="65" width="158" height="158" rx="18" fill="#0F172A" />
  <line x1="550" y1="24" x2="550" y2="346" stroke="#CBD5E1" stroke-width="1" />
  <text x="55" y="42" font-family="{FONT_STACK}" font-size="18" font-weight="700" fill="#0F172A">Concept A: Stowage Bow</text>
  <text x="605" y="42" font-family="{FONT_STACK}" font-size="18" font-weight="700" fill="#0F172A">Concept B: Stowage Monogram K</text>
  {bow_l}
  {bow_d}
  {bow_m}
  {k_l}
  {k_d}
  {k_m}
  {bow_lock_l}
  <text x="128" y="278" font-family="{FONT_STACK}" font-size="11" font-weight="600" letter-spacing="2.4" fill="#475569">NAUGHTIAN</text>
  <text x="127" y="310" font-family="{FONT_STACK}" font-size="34" font-weight="700" letter-spacing="-0.8" fill="#0F172A">Kuberina</text>
  {k_lock_l}
  <text x="678" y="278" font-family="{FONT_STACK}" font-size="11" font-weight="600" letter-spacing="2.4" fill="#475569">NAUGHTIAN</text>
  <text x="677" y="310" font-family="{FONT_STACK}" font-size="34" font-weight="700" letter-spacing="-0.8" fill="#0F172A">Kuberina</text>
</svg>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Kuberina SVG and PNG brand assets.")
    parser.add_argument("--concept", choices=("bow", "k"), default="k")
    parser.add_argument("--out", type=Path, default=Path("docs/assets/brand"))
    parser.add_argument("--no-png", action="store_true")
    parser.add_argument("--comparison-png", type=Path, default=None)
    args = parser.parse_args()
    if args.comparison_png is not None:
        args.comparison_png.parent.mkdir(parents=True, exist_ok=True)
        render_png(build_comparison_sheet_svg(), args.comparison_png, 1100)
        print(f"Wrote comparison sheet: {args.comparison_png}")
        return 0
    written = export_concept(args.concept, args.out, write_pngs=not args.no_png)
    print(f"Generated {len(written)} brand files for concept '{args.concept}' in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
