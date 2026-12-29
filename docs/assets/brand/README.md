# Kuberina Brand Assets (`docs/assets/brand/`)

This folder holds the vector (SVG) and raster (PNG) brand assets for **Kuberina** and
**Naughtian Kuberina** (used on `docs.naughtian.org` and `README.md`).

All assets are generated mathematically from [`build_brand.py`](build_brand.py) on a
30-degree isometric grid with flat three-tone shading and zero gradients.

## Asset inventory

| File pattern | Themes | Description |
|---|---|---|
| `favicon.svg` | Light | Standalone 64×64 vector favicon for web sites |
| `kuberina-icon-<theme>.svg` | `light`, `dark`, `mono-dark`, `mono-light` | Standalone 64×64 geometric `K` icon |
| `kuberina-lockup-<theme>.svg` | `light`, `dark`, `mono-dark`, `mono-light` | Horizontal lockup (`Kuberina`) |
| `naughtian-kuberina-lockup-<theme>.svg` | `light`, `dark`, `mono-dark`, `mono-light` | Horizontal co-branded lockup (`NAUGHTIAN` / `Kuberina`) |
| `naughtian-kuberina-square-<theme>.svg` | `light`, `dark`, `mono-dark`, `mono-light` | 128×128 square badge (`NAUGHTIAN` / `Kuberina`) |
| `png/*.png` | `light`, `dark` | Transparent PNG exports at `512px`, `128px`, `32px` (icons and badges) and `1024px` (lockups) |

## Color tokens

| Role | Light mode | Dark mode |
|---|---|---|
| Top / leading facet | `#38BDF8` | `#7DD3FC` |
| Primary mid facet | `#0284C7` | `#38BDF8` |
| Keel / shadow facet | `#0F2942` | `#0369A1` |
| Wordmark (`Kuberina`) | `#0F172A` | `#F8FAFC` |
| Eyebrow (`NAUGHTIAN`) | `#475569` | `#94A3B8` |

## Regenerate all assets

Edit the grid constants or color tokens in `build_brand.py`, then run:

```shell
uv run --with cairosvg python docs/assets/brand/build_brand.py --concept k --out docs/assets/brand
```

## Notes

- Keep `docs/references/PAPER.md` and `docs/references/PAPER.pdf` free of brand logos to
  preserve academic formatting for IEEE submission.
