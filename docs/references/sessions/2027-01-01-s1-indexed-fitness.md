# Session record — Indexed and delta fitness evaluation (S-1) — 2027-01-01

**Backlog item:** S-1
**Kuberina commit:** `7c817b0` (baseline measurements before `S-1`) and the `S-1` working tree on branch `feat/v0.6.0-stage1` (`7c817b0` + `S-1` changes)
**Instance:** MSC Irina (620 nodes, 4 DaemonSets, 2,714 Pods, 0 groups) at `engine/testdata/irina_infra.yaml` and `engine/testdata/irina_workloads.yaml` (pre-`B-2` dataset)
**Host:** WSL2 Linux on x86_64 Windows host
**Raw output:** `docs/plans/benchmarks/s1-indexed-fitness/before_*.txt` (`7c817b0`) and `docs/plans/benchmarks/s1-indexed-fitness/after_*.txt` (`S-1`)

## What was measured

This session measured the performance and numerical parity of `S-1` (load-time integer index resolution, O(|N| + |P|) topology spread evaluation, precomputed `FitnessIndex`, and `DeltaEvaluator`):

1. Per-term runtime of `compute_fitness` in `engine/examples/fitness_timing.rs` on the MSC Irina FFD seed.
1. Phase 1 FFD seed fitness and warnings in full-packing mode and `--headroom 20` mode (`--no-ga`).
1. Phase 2 GA final fitness, scorecard counts, and runtime across 1,000 generations in full-packing mode and `--headroom 20` mode.

## Commands

From `engine/` inside WSL2, after `cargo build --release`:

```shell
cargo run --release --example fitness_timing
./target/release/kuberina-engine --infra testdata/irina_infra.yaml \
    --workloads testdata/irina_workloads.yaml --no-ga --no-color --out /tmp/s1_after_full_noga.yaml
./target/release/kuberina-engine --infra testdata/irina_infra.yaml \
    --workloads testdata/irina_workloads.yaml --headroom 20 --no-ga --no-color \
    --out /tmp/s1_after_h20_noga.yaml
./target/release/kuberina-engine --infra testdata/irina_infra.yaml \
    --workloads testdata/irina_workloads.yaml --no-color --out /tmp/s1_after_full_ga.yaml
./target/release/kuberina-engine --infra testdata/irina_infra.yaml \
    --workloads testdata/irina_workloads.yaml --headroom 20 --no-color \
    --out /tmp/s1_after_h20_ga.yaml
```

## Results

### Per-term timing (`fitness_timing`, 50 calls on FFD seed)

| Function | Before (`7c817b0`) | After (`S-1`) | Change |
|---|---:|---:|---:|
| `compute_fitness` (total) | 6.329 ms/call | 0.173 ms/call | 36.6x faster |
| `affinity_violations` | 4.393 ms/call | 0.076 ms/call | 57.8x faster |
| `topology_spread_penalty` | 1.784 ms/call | 0.059 ms/call | 30.2x faster |
| `fragmentation` | 0.004 ms/call | 0.004 ms/call | unchanged |
| `utilization_variance` | 0.002 ms/call | 0.003 ms/call | +0.001 ms (noise) |
| `count_active_nodes` | 0.035 ms/call | 0.001 ms/call | 35.0x faster |

`compute_fitness` runs below the 1.000 ms/call target on the 620-node, 2,714-Pod benchmark.

### Phase 1 FFD seed parity (`--no-ga`)

| Quantity | Full packing (`7c817b0`) | Full packing (`S-1`) | `--headroom 20` (`7c817b0`) | `--headroom 20` (`S-1`) |
|---|---:|---:|---:|---:|
| Seed fitness | 1,587,653.1260 | 1,587,653.1260 | 2,311,466.1293 | 2,311,466.1293 |
| Active nodes | 540 / 620 | 540 / 620 | 615 / 620 | 615 / 620 |
| Soft affinity rules unmet | 1,017 | 1,017 | 1,099 | 1,099 |
| Topology spread penalty | 16.00 | 16.00 | 23.00 | 23.00 |

Both FFD seed scores match `7c817b0` and `7da3068` to the last digit.

### Phase 2 GA parity and runtime (1,000 generations)

| Quantity | Full packing (`7c817b0`) | Full packing (`S-1`) | `--headroom 20` (`7c817b0`) | `--headroom 20` (`S-1`) |
|---|---:|---:|---:|---:|
| Final fitness | 1,411,270.6189 | 1,411,270.6189 | 1,874,399.1213 | 1,874,399.1213 |
| Active nodes | 499 / 620 | 499 / 620 | 497 / 620 | 497 / 620 |
| Fragmentation | 1,403,965.50 | 1,403,965.50 | 1,867,772.00 | 1,867,772.00 |
| Soft affinity rules unmet | 454 | 454 | 305 | 305 |
| Topology spread penalty | 15.00 | 15.00 | 44.00 | 44.00 |
| Phase 2 (GA) time | 1,277.02 s | 46.15 s | 1,253.50 s | 50.84 s |
| Total wall time | 1,277.05 s | 46.20 s | 1,253.61 s | 50.92 s |

Note on `7da3068` vs `7c817b0` (`6a637b6`): at `7da3068`, the GA used blind uniform crossover and reached full-packing fitness 1,518,026.6505. Commit `006b1ab` introduced capacity-safe crossover (`crossover_within_capacity`), so `7c817b0` (`6a637b6`) starts from the same FFD seed (1,587,653.1260) and reaches 1,411,270.6189 in full-packing mode. `S-1` matches `7c817b0` to the last digit in both modes while reducing Phase 2 runtime from 1,277.02 s to 46.15 s (27.7x faster) and from 1,253.50 s to 50.84 s (24.7x faster).

## Findings

- **Integer index resolution and single-pass spread counting eliminate the hash bottleneck.** Resolving `affinity_indices` and deduplicated `anti_affinity_indices` during `load_workloads`, replacing `HashSet` in `count_active_nodes` with a `Vec<bool>`, and pre-indexing topology domains in `O(|N| + |P|)` cut `compute_fitness` from 6.329 ms/call to 0.173 ms/call.
- **Exact floating-point summation order is necessary for GA trajectory parity.** Accumulating node waste dimension-by-dimension into `total_waste` across `0..nodes.len()` in `compute_fragmentation` and summing capacity overflow dimension-by-dimension in `overflow_from_loads` preserves bit-for-bit equality with `7c817b0`. An intermediate per-node sum in an earlier test run changed rounding on fractional `--headroom 20` capacities and caused the `--headroom 20` GA trajectory to diverge after generation 20 (`1,853,127.1314` instead of `1,874,399.1213`).
- **`DeltaEvaluator` matches full `compute_fitness` across moves, swaps, and `UNPLACED` transitions.** Unit tests verify that incremental updates agree with full `compute_fitness` within `1e-9` across all scorecard fields.
