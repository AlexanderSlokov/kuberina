# Session record — Go verifier parity check across 37 blueprints — 2026-12-29

**Backlog item:** C-4 · **RFC:** [RFC-0002](../../explanation/rfc/0002-unified-go-cli-and-ste-names.md)
**Base commit:** `865fbc5` (with `cli/internal/ir` and `cli/internal/check` built on `feat/v0.5.0-unified-cli`)
**Host:** Linux x86_64 (WSL2), Go 1.27.4, Python via `uv 0.13.15`
**Raw output:** `docs/plans/benchmarks/v0.5.0-go-verifier-parity.txt`

## What we measured

Before removing the Python `inspector/` directory, we ran `inspector/inspector.py` and
`bin/kuberina check --no-color` side by side on all 37 recorded blueprints in the
repository:

1. 1 MSC Irina full-packing blueprint (`7da3068`, 620 nodes, 2,714 Pods).
1. 16 Alibaba `cluster-trace-gpu-v2023` consolidation blueprints (`exp1-consolidation`,
   seeds 42 to 45 at 60%, 70%, 80%, and 90% load).
1. 20 Alibaba `cluster-trace-gpu-v2023` overload blueprints (`exp2-overload`, seeds 42
   to 51 for both `phase1` and `phase1+ga`).

For each blueprint, we compared the hard constraint verdict, the soft affinity violation
count, the reported GPU allocation string, and the wall-clock runtime.

## Commands

```shell
make cli-build bench-build bench-alibaba-fetch
cd bench
for s in 42 43 44 45 46 47 48 49 50 51; do
  uv run --with pyyaml python -m alibaba.adapter \
    --nodes alibaba/data/openb_node_list_gpu_node.csv \
    --pods alibaba/data/openb_pod_list_default.csv \
    --seed "$s" \
    --out "alibaba/out/seed$s"
done
# Compare inspector/inspector.py against bin/kuberina check --no-color on all 37 blueprints
```

## Results

| Benchmark suite | Blueprints checked | Verdict and metric differences | Python runtime range | Go runtime range |
|---|---|---|---|---|
| MSC Irina (`7da3068`) | 1 | `0` (`hard_ok=True`, `566` soft affinity violations) | `0.70 s` | `0.14 s` |
| Alibaba consolidation (`exp1`) | 16 | `0` (`hard_ok=True`, `0` affinity violations) | `1.49 s` to `2.18 s` | `0.14 s` to `0.34 s` |
| Alibaba overload (`exp2`) | 20 | `0` (`hard_ok=True`, exact GPU allocation to `0.01%`) | `3.23 s` to `3.67 s` | `0.25 s` to `0.33 s` |
| **Total** | **37** | **0 differences** | `0.70 s` to `3.67 s` | `0.14 s` to `0.34 s` |

## Findings

- `bin/kuberina check` matches `inspector/inspector.py` on all 37 blueprints with zero
  differences in hard constraint verdicts, soft affinity counts, and GPU allocation
  percentages.
- `bin/kuberina check` runs `5.0x` faster on MSC Irina and `10x` to `13x` faster on the
  10,866-Pod Alibaba overload blueprints, with no Python runtime dependency.
- Note on input checksums: seeds 46 to 51 matched `exp2-overload/instances.sha256`
  byte-for-byte; seeds 42 to 45 differed only in the generated comment header because
  those seeds were originally generated with `--log` flags alongside `--seed`.
