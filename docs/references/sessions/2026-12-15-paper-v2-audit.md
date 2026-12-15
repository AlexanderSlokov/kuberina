# Session record — Independent inspector audit for Paper v2 — 2026-12-15

**Backlog item:** P-2
**Commit measured:** `71efda0` (auditing the saved `7da3068` MSC Irina blueprint from `docs/plans/benchmarks/alibaba-gpu-v2023/x8-x9/7da3068/irina-full/kuberina_solution.yaml.gz`).
**Host:** Linux x86_64 (WSL2), `uv` Python environment.
**Raw output:** `docs/plans/benchmarks/alibaba-gpu-v2023/x8-x9/7da3068/irina-full/inspector.txt`.

## What we measured

The session record `2026-11-08-ga-moves-within-capacity.md` noted that `inspector/inspector.py` had not yet been run on the `7da3068` MSC Irina full-packing blueprint (`527` active nodes, `566` solver-reported soft affinity violations). Before finalizing Paper v2, we decompressed the archived blueprint and ran the independent validator against `solver/testdata/irina_infra.yaml` and `solver/testdata/irina_workloads.yaml`.

## Commands

```shell
gunzip -c docs/plans/benchmarks/alibaba-gpu-v2023/x8-x9/7da3068/irina-full/kuberina_solution.yaml.gz > /tmp/irina_7da3068.yaml
uv run --with pyyaml python3 inspector/inspector.py \
  --infra solver/testdata/irina_infra.yaml \
  --workloads solver/testdata/irina_workloads.yaml \
  --solution /tmp/irina_7da3068.yaml \
  --output /tmp/irina_7da3068.html \
  > docs/plans/benchmarks/alibaba-gpu-v2023/x8-x9/7da3068/irina-full/inspector.txt
```

## Results

| Inspector check | Reported value |
|---|---|
| Selector violations | `0` |
| Capacity overflow (CPU, RAM, GPU, storage, disk R/W, net in/out) | `0.00` on all 8 dimensions |
| GPU device violations | `0` |
| Unassigned Pods | `0` |
| Soft affinity violations | `566` |
| Placement problems | `0` |

## Findings

- The independent validator agrees with the `kuberina-solver` scorecard on `7da3068` to the exact integer: `0` hard violations across all eight post-DaemonSet dimensions and selectors, `0` unassigned Pods, and `566` soft affinity violations.
- Every Kuberina blueprint reported in `docs/references/PAPER.md` (§6 and §7) now has an archived `inspector/inspector.py` verification record.
