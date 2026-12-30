# TODO

This file holds open decisions for the Founder before they become roadmap or backlog
items. When a decision becomes a task in [BACKLOG.md](BACKLOG.md), remove it from this
file. When an item is complete, remove it.

For active engineering tasks in dependency order, see [BACKLOG.md](BACKLOG.md). For
release milestones, see [ROADMAP.md](ROADMAP.md).

## For the Founder

No open Founder decisions.

## Resume state — `v0.6.0` Stage 1 (`feat/v0.6.0-stage1`)

Work on `v0.6.0` Stage 1A–1C paused cleanly on branch `feat/v0.6.0-stage1` (from
`6a637b6`).

### Completed and verified

- **`M-1` (`docs/references/ir-v1.md`, `cli/internal/ir/`, `cli/internal/convert/`):**
  Added optional `limits.ram` (with zero-preserving YAML round-trip), renamed `observed`
  to `usage` outright with no alias, updated `kuberina convert` to sum non-init
  `resources.limits.memory`, and added golden unit tests. Removed from `BACKLOG.md` and
  recorded in `CHANGELOG.md`.
- **`K-2` Go verifier and documentation (`docs/references/ir-v1.md` §3.1.2,
  `cli/internal/check/`):** Documented accepted `topologyKey` mappings in `ir-v1.md`
  §3.1.2 and added `topologySpread` group skew evaluation and reporting in
  `kuberina check` (`cli/internal/check/spread.go`, `spread_test.go`).

### In progress

- **`S-1` baseline logs (`docs/plans/benchmarks/s1-indexed-fitness/`):** Captured
  pre-`S-1` reference logs at `6a637b6`:
  - `before_fitness_timing.txt`: `6.329 ms/call` (`affinity_violations 4.393 ms/call`,
    `topology_spread_penalty 1.784 ms/call`).
  - `before_irina_full_no_ga.txt`: `1587653.1260` (540/620 nodes, 1,017 affinity rules
    unmet, spread penalty `16.00`).
  - `before_irina_h20_no_ga.txt`: `2311466.1293` (615/620 nodes, 1,099 affinity rules
    unmet, spread penalty `23.00`).
  - `before_irina_full_ga.txt`: `1411270.6189` (499/620 nodes, 454 affinity rules unmet,
    1,277.02 s, 1,000 generations).
  - Remaining for `S-1`: capture `before_irina_h20_ga.txt`, implement indexed and delta
    fitness in `engine/src/`, verify `< 1 ms` `compute_fitness` and exact parity, and
    write `docs/references/sessions/2026-12-30-s1-indexed-fitness.md`.
- **`K-2` engine scoring:** Remaining work is `engine/src/` `topology.kubernetes.io/zone`
  and `kubernetes.io/hostname` scoring plus the `cli/testdata/manifests` regression test.

### Remaining backlog tasks in execution order

1. Complete `S-1` (`engine/src/` + session record) on pre-`B-2` MSC Irina data.
2. Complete `K-2` (`engine/src/` + regression test).
3. Complete `M-2` (`engine/src/` `limits.ram`, `usage` rename, `--pack-memory-by`,
   `memoryLimits`, `--headroom` help) and verify pre-`B-2` MSC Irina FFD seed parity
   (`1,587,653.1260` and `2,311,466.1293`) before `B-2` overwrites `irina_*.yaml`.
4. Complete `B-2` (`bench/gen_irina_testdata.py`, regenerated `irina_*.yaml`, `engine/`
   and `kuberina check` gang rules, session record).
5. Complete `M-3` (`kuberina solve` and `kuberina check` `--pack-memory-by`, `README.md`,
   `ir-v1.md`, session record).
6. Complete `K-1` (`kuberina check --html` divergence view) and remaining `BACKLOG.md` /
   `CHANGELOG.md` entries.
7. Stop before `B-4` and `P-3` unless explicitly scheduled next.

## Future documentation ideas (not yet scheduled)

- Write task guides in `docs/how-to/` for fractional GPU sharing (`gpuDevices`,
  `gpuMilli`) and benchmark admission modes (`--admission`).
- Rewrite `docs/DESIGN.md` in ASD-STE100 and move it into `docs/explanation/` so all
  sections match the `cli/` and `engine/` architecture after `v0.5.0`.
