# Session record — Memory packing modes on fixture and MSC Irina (M-3) — 2027-01-01

**Backlog item:** M-3
**Kuberina commit:** `06f23880303815cd4b3f863398884b013639ad5e` (`06f2388`) plus working tree changes on branch `feat/v0.6.0-stage1`
**Instances:**
- 16-Pod memory-overcommit fixture (1 node `node-a`: 32 CPU, 64 GiB RAM; 16 Pods `apps/worker`: 1 CPU, `requests.ram: 4Gi`, `limits.ram: 8Gi`)
- MSC Irina (620 nodes, 4 DaemonSets, 2,722 Pods, 4 Pod groups) at `engine/testdata/irina_infra.yaml` and `engine/testdata/irina_workloads.yaml`
**Host:** WSL2 Linux on x86_64 Windows host
**Raw output:** `docs/plans/benchmarks/m3-memory-packing/`

## What was measured

This session measured the solver and independent verifier (`kuberina check`) for the `--pack-memory-by` modes (`request`, `usage-p99`, and `limit`) after `M-2` implementation:

1. On the 16-Pod / 64-GiB node fixture, the runs measured `request` mode (overcommit reporting), `limit` mandatory mode (capacity failure), and `limit` free-admission mode (`8` placed, `8` unplaced).
1. On the MSC Irina benchmark, the runs measured `--pack-memory-by request`, `--pack-memory-by usage-p99`, and `--pack-memory-by limit` with `--no-ga` to verify fallback behavior when workloads omit `usage` and `limits.ram`.

## Commands

From the repository root inside WSL2, after `make cli-build` and `cd engine && cargo build --release`:

```shell
./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra /tmp/m3_fixture/infra.yaml --workloads /tmp/m3_fixture/workloads.yaml \
    --out /tmp/m3_fixture/bp_request.yaml --pack-memory-by request --no-ga
./bin/kuberina check --no-color --infra /tmp/m3_fixture/infra.yaml \
    --workloads /tmp/m3_fixture/workloads.yaml --blueprint /tmp/m3_fixture/bp_request.yaml \
    --pack-memory-by request

./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra /tmp/m3_fixture/infra.yaml --workloads /tmp/m3_fixture/workloads.yaml \
    --out /tmp/m3_fixture/bp_limit.yaml --pack-memory-by limit --no-ga
./bin/kuberina check --no-color --infra /tmp/m3_fixture/infra.yaml \
    --workloads /tmp/m3_fixture/workloads.yaml --blueprint /tmp/m3_fixture/bp_limit.yaml \
    --pack-memory-by limit

./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra /tmp/m3_fixture/infra.yaml --workloads /tmp/m3_fixture/workloads.yaml \
    --out /tmp/m3_fixture/bp_limit_free.yaml --pack-memory-by limit --admission free --no-ga
./bin/kuberina check --no-color --infra /tmp/m3_fixture/infra.yaml \
    --workloads /tmp/m3_fixture/workloads.yaml --blueprint /tmp/m3_fixture/bp_limit_free.yaml \
    --pack-memory-by limit

./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra engine/testdata/irina_infra.yaml --workloads engine/testdata/irina_workloads.yaml \
    --out /tmp/m3_irina/irina_request_ffd.yaml --pack-memory-by request --no-ga
./bin/kuberina check --no-color --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml \
    --blueprint /tmp/m3_irina/irina_request_ffd.yaml --pack-memory-by request

./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra engine/testdata/irina_infra.yaml --workloads engine/testdata/irina_workloads.yaml \
    --out /tmp/m3_irina/irina_usage_p99_ffd.yaml --pack-memory-by usage-p99 --no-ga
./bin/kuberina check --no-color --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml \
    --blueprint /tmp/m3_irina/irina_usage_p99_ffd.yaml --pack-memory-by usage-p99

./bin/kuberina solve --no-color --engine engine/target/release/kuberina-engine \
    --infra engine/testdata/irina_infra.yaml --workloads engine/testdata/irina_workloads.yaml \
    --out /tmp/m3_irina/irina_limit_ffd.yaml --pack-memory-by limit --no-ga
./bin/kuberina check --no-color --infra engine/testdata/irina_infra.yaml \
    --workloads engine/testdata/irina_workloads.yaml \
    --blueprint /tmp/m3_irina/irina_limit_ffd.yaml --pack-memory-by limit
```

## Results

### 16-Pod / 64-GiB node fixture (`fixture_request.txt`, `fixture_limit.txt`)

| Quantity | `request` | `limit` (mandatory) | `limit` (`--admission free`) |
|---|---:|---:|---:|
| `kuberina solve` exit code | 0 | 1 | 0 |
| Pods placed / unplaced | 16 / 0 | 16 / 0 (infeasible) | 8 / 8 |
| Seed fitness | 26.0000 | 1,640,026.0000 | 1,730.0000 |
| Wall time | 0.02 s | 0.03 s | 0.03 s |
| `memoryLimits.node-a.limits` | 128 | 128 | 64 |
| `memoryLimits.node-a.allocatable` | 64 | 64 | 64 |
| `memoryLimits.node-a.overcommitted` | `true` | `true` | `false` |
| `kuberina check` exit code | 0 | 1 | 0 |
| `kuberina check` hard violations | 0 | 1 (`RAM: 64.00 over capacity`) | 0 |

- In `request` mode, both `kuberina-engine` and `kuberina check` reported the memory overcommit warning on `node-a`, and `kuberina check` passed with `0 hard constraint violations`.
- In `limit` mandatory mode, `kuberina-engine` failed with exit code `1` (`ram: needs 64.00 more GiB than available`), and `kuberina check` reported `RAM: 64.00 over capacity`.
- In `limit` mode with `--admission free`, the solver placed `8` Pods (`apps/worker-0000` through `apps/worker-0007`), declined `8` Pods, set `overcommitted: false`, and passed `kuberina check` with `0 hard constraint violations`.

### MSC Irina Phase 1 FFD (`--no-ga`)

| Quantity | `request` (`irina_request_ffd.txt`) | `usage-p99` (`irina_usage_p99_ffd.txt`) | `limit` (`irina_limit_ffd.txt`) |
|---|---:|---:|---:|
| `kuberina solve` exit code | 0 | 0 | 0 |
| Pods placed | 2,722 / 2,722 | 2,722 / 2,722 | 2,722 / 2,722 |
| Seed fitness | 1,586,736.1301 | 1,586,736.1301 | 1,586,736.1301 |
| Active nodes | 540 / 620 | 540 / 620 | 540 / 620 |
| Soft affinity unmet | 1,011 | 1,011 | 1,011 |
| Topology spread penalty | 15.00 | 15.00 | 15.00 |
| Load time | 0.04 s | 0.04 s | 2.48 s |
| Phase 1 time | 0.01 s | 0.01 s | 0.01 s |
| Total wall time | 0.05 s | 0.07 s | 2.50 s |
| `kuberina check` hard violations | 0 | 0 | 0 |

## Findings

- **Fixture modes separate request packing from limit-safe packing.** Packing 16 Pods with `requests.ram: 4Gi` and `limits.ram: 8Gi` onto one 64-GiB node succeeds in `request` mode with `memoryLimits.node-a.overcommitted: true`, fails in `limit` mandatory mode, and admits `8` Pods with `overcommitted: false` in `limit --admission free` mode.
- **MSC Irina metrics stay unchanged under `usage-p99` and `limit` fallback.** None of the 2,722 Pods in `engine/testdata/irina_workloads.yaml` define `usage` or `limits.ram`, so all three modes fall back to `requests.ram` and produce the exact same seed fitness (`1,586,736.1301`), active node count (`540 / 620`), and `0` hard constraint violations.
- **Per-Pod `limit` fallback warnings increase load time on large manifests.** In `--pack-memory-by limit` mode on MSC Irina, `kuberina-engine` emitted 2,722 per-Pod fallback warnings (`has no limits.ram; using requests.ram for --pack-memory-by limit`), which raised load time from `0.04 s` to `2.48 s` (total wall time `2.50 s` vs `0.05 s` in `request` mode). `kuberina check --pack-memory-by limit` also emitted the same 2,722 fallback warnings.
