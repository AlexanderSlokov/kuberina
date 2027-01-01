# Session record — Pod groups (gangs) on the MSC Irina benchmark (B-2) — 2027-01-01

**Backlog item:** B-2
**Kuberina commit:** `06f23880303815cd4b3f863398884b013639ad5e` (`06f2388`) plus `B-2` working tree changes on branch `feat/v0.6.0-stage1`
**Instance:** MSC Irina (620 nodes, 4 DaemonSets, 2,722 Pods, 4 Pod groups) at `engine/testdata/irina_infra.yaml` and `engine/testdata/irina_workloads.yaml`
**Host:** WSL2 Linux on x86_64 Windows host
**Raw output:** `docs/plans/benchmarks/b2-irina-gangs/`

## What was measured

This session measured the solver behavior and independent verification results after `B-2` added IR v1 headers and four Pod groups (`groups:`) to the MSC Irina workload generator:

1. `training-gpu-gang`: `ai/training-worker` (16 Pods, 4 GPUs each, `min_members: 16`, `colocate: false`, `nodeSelector: {gpu: nvidia-a100}`).
1. `ab-test-gang`: `platform/ab-test-engine` (20 Pods, 1 CPU and 2 GiB RAM each, `min_members: 20`, `colocate: true`).
1. `feature-flags-gang`: `platform/feature-flags` (20 Pods, 1 CPU and 2 GiB RAM each, `min_members: 20`, `colocate: true`).
1. `tight-all-or-nothing`: `workers/tight-batch-worker` (8 Pods, 5.5 CPU and 25 GiB RAM each = 44 CPU and 200 GiB RAM, `min_members: 8`, `colocate: true`, `nodeSelector: {tier: standard}`).

The session recorded:

1. Phase 1 FFD seed fitness and runtime with `--no-ga` in full-packing mode, `--headroom 20` mode, and `--admission free` mode.
1. Phase 2 GA final fitness, scorecard counts, active node counts, and runtime in full-packing mode and `--headroom 20` mode.
1. Independent constraint verification of every blueprint with `bin/kuberina check`.
1. Mandatory-mode failure and `--admission free` gang decline on a 1-node unplaceable gang fixture (`unplaceable_gang_check.txt`).

## Commands

From the repository root inside WSL2, after `make cli-build` and `cd engine && cargo build --release`:

```shell
./engine/target/release/kuberina-engine --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --no-ga --no-color \
    --out /tmp/irina_b2_full_ffd.yaml
./bin/kuberina check --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --blueprint /tmp/irina_b2_full_ffd.yaml

./engine/target/release/kuberina-engine --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --headroom 20 --no-ga --no-color \
    --out /tmp/irina_b2_h20_ffd.yaml
./bin/kuberina check --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --blueprint /tmp/irina_b2_h20_ffd.yaml

./engine/target/release/kuberina-engine --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --admission free --no-ga --no-color \
    --out /tmp/irina_b2_free_ffd.yaml
./bin/kuberina check --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --blueprint /tmp/irina_b2_free_ffd.yaml

./engine/target/release/kuberina-engine --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --no-color \
    --out /tmp/irina_b2_full_ga.yaml
./bin/kuberina check --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --blueprint /tmp/irina_b2_full_ga.yaml

./engine/target/release/kuberina-engine --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --headroom 20 --no-color \
    --out /tmp/irina_b2_h20_ga.yaml
./bin/kuberina check --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml --blueprint /tmp/irina_b2_h20_ga.yaml
```

## Results

### Phase 1 FFD seed (`--no-ga`) vs pre-`B-2` (`S-1`) baseline

| Quantity | Full (`S-1`, 2,714 Pods) | Full (`B-2`, 2,722 Pods) | `--headroom 20` (`S-1`, 2,714 Pods) | `--headroom 20` (`B-2`, 2,722 Pods) |
|---|---:|---:|---:|---:|
| Seed fitness | 1,587,653.1260 | 1,586,736.1301 | 2,311,466.1293 | 2,310,582.1310 |
| Active nodes | 540 / 620 | 540 / 620 | 615 / 620 | 615 / 620 |
| Soft affinity unmet | 1,017 | 1,011 | 1,099 | 1,099 |
| Topology spread penalty | 16.00 | 15.00 | 23.00 | 23.00 |
| Phase 1 time | 0.01 s | 0.01 s | 0.01 s | 0.01 s |
| Total wall time | 0.04 s | 0.05 s | 0.05 s | 0.06 s |
| `kuberina check` hard violations | — | 0 | — | 0 |

With `--admission free --no-ga`, the engine placed all 2,722 Pods with 0 unplaced Pods, seed fitness `1,586,736.1301`, GPU allocation `152.00 / 800` (`19.00%`), total wall time `0.05 s`, and `0` hard constraint violations in `kuberina check`.

### Phase 2 GA (population 1,024, max 1,000 generations) vs pre-`B-2` (`S-1`) baseline

| Quantity | Full (`S-1`, 2,714 Pods) | Full (`B-2`, 2,722 Pods) | `--headroom 20` (`S-1`, 2,714 Pods) | `--headroom 20` (`B-2`, 2,722 Pods) |
|---|---:|---:|---:|---:|
| Final fitness | 1,411,270.6189 | 1,417,053.1276 | 1,874,399.1213 | 1,855,252.1411 |
| Active nodes | 499 / 620 | 496 / 620 | 497 / 620 | 491 / 620 |
| Soft affinity unmet | 454 | 449 | 305 | 298 |
| Topology spread penalty | 15.00 | 14.00 | 44.00 | 40.00 |
| Gang penalty | 0 | 0 | 0 | 0 |
| Phase 2 (GA) time | 46.15 s | 54.91 s | 50.84 s | 60.46 s |
| Total wall time | 46.20 s | 54.97 s | 50.92 s | 60.53 s |
| `kuberina check` hard violations | — | 0 | — | 0 |

In full-packing mode, the GA stopped early at generation 991 (relative gain below 0.0100% for 200 generations after generation 990). In `--headroom 20` mode, the GA ran all 1,000 generations.

### Unplaceable gang fixture (`docs/plans/benchmarks/b2-irina-gangs/unplaceable_gang_check.txt`)

- **Mandatory mode:** `kuberina-engine` exited non-zero (`1`), reported `Cap: 1040000 | Sel: 0 | Gang: 520000`, and `kuberina check` failed (`Check failed: hard constraint violations found.`).
- **Free admission mode (`--admission free`):** `kuberina-engine` exited `0`, placed `core/small-0` on `n0`, placed `0` members of `unplaceable-gang` (`2 unplaced`), and `kuberina check` passed with `0 hard constraint violations`.

## Findings

- **Atomic gang placement and GA group operators keep all four Irina gangs feasible.** Both Phase 1 FFD and Phase 2 GA place all 2,722 Pods with zero capacity, selector, and gang violations across full packing and `--headroom 20`. `kuberina check` independently confirms `0 hard constraint violations` on all five Irina blueprints (`irina_b2_full_ffd`, `irina_b2_h20_ffd`, `irina_b2_free_ffd`, `irina_b2_full_ga`, `irina_b2_h20_ga`).
- **Group evaluation and operators add measurable GA runtime.** Phase 2 GA wall time increased from 46.15 s to 54.91 s (+19.0%) in full packing and from 50.84 s to 60.46 s (+18.9%) in `--headroom 20` relative to `S-1`. Full-packing GA final fitness also ended higher (worse) at `1,417,053.1276` vs `1,411,270.6189` in `S-1` because the 8 added `tight-batch-worker` Pods (44 CPU, 200 GiB RAM) and the 3 `colocate: true` gangs constrain node packing, even though active node count dropped from 499 to 496.
- **Tight all-or-nothing demand leaves narrow margin under `--headroom 20`.** `tight-all-or-nothing` requests 44.0 CPU and 200.0 GiB RAM on `tier: standard` nodes whose `--headroom 20` planning limit is 49.40 CPU and 202.60 GiB RAM (after DaemonSet subtraction), leaving 2.60 GiB RAM slack on the host node.
