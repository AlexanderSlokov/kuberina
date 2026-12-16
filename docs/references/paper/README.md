# Kuberina Paper Source (`docs/references/paper/`)

This folder holds the reproducible figure scripts and two-column LaTeX source for
[`docs/references/PAPER.md`](../PAPER.md) and [`docs/references/PAPER.pdf`](../PAPER.pdf)
(Preprint Version 3, Zenodo Concept DOI `10.5281/zenodo.21582491`).

## Files

- `main.tex`: Two-column LaTeX preprint manuscript.
- `references.bib`: Peer-reviewed and primary specification bibliography.
- `build_figures.py`: Entry point that writes all four vector figures to `figures/` as
  `.pdf` (for LaTeX) and `.svg` (for GitHub Markdown).
- `fig_pipeline.py`, `fig_stranding.py`, `fig_alibaba.py`, `trace_series.py`,
  `plot_theme.py`: Modular figure generators reading the archived v0.4.0 benchmark data in
  `docs/plans/benchmarks/alibaba-gpu-v2023/exp2-overload/`.
- `test_paper_figures.py`: Automated tests for trace extraction and vector figure generation.

## Build the figures and PDF

From the repository root:

```shell
make paper-figures
make paper-test
cd docs/references/paper && tectonic main.tex && mv main.pdf ../PAPER.pdf
```
