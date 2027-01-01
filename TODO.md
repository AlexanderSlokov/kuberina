# TODO

This file holds open decisions for the Founder before they become roadmap or backlog
items. When a decision becomes a task in [BACKLOG.md](BACKLOG.md), remove it from this
file. When an item is complete, remove it.

For active engineering tasks in dependency order, see [BACKLOG.md](BACKLOG.md). For
release milestones, see [ROADMAP.md](ROADMAP.md).

## For the Founder

No open Founder decisions.

## Resume state — `v0.6.0` Stage 1 (`feat/v0.6.0-stage1`)

Work on `v0.6.0` Stage 1A–1C paused cleanly on branch `feat/v0.6.0-stage1` (on top of
commit `7c817b0`). Every test suite and linter passes (`make test && make cli-lint
engine-lint` exited `0`).

### Completed and verified since `7c817b0`

- **`M-1`** (completed in `7c817b0`): `limits.ram`, `usage` rename (no `observed` alias),
  and `kuberina convert` support.
- **`S-1` (`engine/src/{model,target_resolution,fitness,fitness_index,fitness_delta,parser,phase2_ga,lib}.rs`):**
  Completed load-time integer index resolution, single-pass spread indexing, precomputed
  `FitnessIndex`, and `DeltaEvaluator` without changing RNG sequences or floating-point
  summation order.
  - Raw logs in `docs/plans/benchmarks/s1-indexed-fitness/` (`before_irina_h20_ga.txt` and
    `after_*.txt`) and session record in
    `docs/references/sessions/2027-01-01-s1-indexed-fitness.md`.
  - `compute_fitness`: `0.173 ms/call` on the FFD seed (down from `6.329 ms/call`,
    `< 1 ms`).
  - Exact parity on pre-`B-2` MSC Irina: full FFD seed `1587653.1260`, `--headroom 20`
    FFD seed `2311466.1293`, full GA final `1411270.6189` (`46.15 s` vs `1277.02 s`),
    and `--headroom 20` GA final `1874399.1213` (`50.84 s` vs `1253.50 s`).
- **`K-2` (`engine/src/{spread,lib,fitness_index,fitness_delta,parser}.rs`,
  `engine/tests/topology_spread.rs`):** Completed standard Kubernetes `topologyKey`
  scoring (`topology.kubernetes.io/zone`, `topology.kubernetes.io/rack`,
  `kuberina.io/rack`, `kubernetes.io/hostname`, and arbitrary labels), empty-key parse
  rejection, and `cli/testdata/manifests` regression tests.
- **`M-2` (`engine/src/{memory_pack,lib,model,parser,main,blueprint_yaml,console_report}.rs`,
  `engine/tests/memory_packing.rs`):** Renamed `observed` to `usage` outright, parsed
  `limits.ram`, implemented `--pack-memory-by request | usage-p99 | usage-peak | limit`,
  added `metadata.packMemoryBy` and `memoryLimits` in `blueprint.yaml` plus console
  overcommit warnings, and updated `--headroom` `--help` text. Verified pre-`B-2` MSC
  Irina FFD seed parity (`1587653.1260` and `2311466.1293`).
- Removed `S-1`, `K-2`, and `M-2` from `BACKLOG.md` and recorded them in `CHANGELOG.md`.

### In progress (`B-2`)

- **Pre-`B-2` MSC Irina files are still untouched:** `bench/gen_irina_testdata.py`,
  `engine/testdata/irina_*.yaml`, and `research/testdata/irina_*.yaml` have not been
  changed or regenerated yet.
- **Go verifier gang check (`cli/internal/check/`):** `ResolveGroups` and `VerifyGangs`
  are drafted and wired in `cli/internal/check/gangs.go`, `model.go`, `prepare.go`, and
  `verify.go` (compiling cleanly with `make test` and `make cli-lint`).
  - Remaining in `cli/internal/check/`: print `Report.GangViolations` in
    `cli/internal/check/report.go` and add unit tests in `cli/internal/check/gangs_test.go`.
- **Engine gang enforcement and testdata (`engine/`, `bench/`):**
  - Remaining: enforce `colocate` and `group.nodeSelector` and the admission `placed == 0`
    `min_members` rule in `engine/src/` (`gangs.rs`, `parser.rs`, `fitness.rs`,
    `phase1_ffd.rs`), update `bench/gen_irina_testdata.py` and
    `bench/tests/test_gen_irina_workloads.py`, regenerate `engine/testdata/irina_*.yaml`
    and `research/testdata/irina_*.yaml`, update `irina_ffd_seed_fitness_matches_recorded_baseline`
    in `engine/tests/integration.rs`, add `engine/tests/gangs.rs`, verify blueprints with
    `bin/kuberina check`, and write the `B-2` session record.

### Remaining backlog tasks in execution order

1. Finish `B-2` (remaining Go `report.go` + `gangs_test.go`, Rust engine gang
   enforcement, `bench/gen_irina_testdata.py`, regenerated `irina_*.yaml`, `kuberina check`
   verification, and `docs/references/sessions/YYYY-MM-DD-b2-irina-gangs.md`).
2. Complete `M-3` (`kuberina solve` and `kuberina check` `--pack-memory-by`,
   `cli/internal/ir/` `PackMemoryBy`/`MemoryLimits`, `README.md`, `docs/references/ir-v1.md`
   §4, and session record).
3. Complete `K-1` (`kuberina check --html` per-node `requests`-vs-`usage` divergence view,
   byte-identical output when `usage` is absent), remove completed tasks from
   `BACKLOG.md`, update `CHANGELOG.md`, and remove this `## Resume state` section.
4. Stop before `B-4` and `P-3`, then run full `make test` and `make cli-lint engine-lint`.

## Future documentation ideas (not yet scheduled)

- Write task guides in `docs/how-to/` for fractional GPU sharing (`gpuDevices`,
  `gpuMilli`) and benchmark admission modes (`--admission`).
- Rewrite `docs/DESIGN.md` in ASD-STE100 and move it into `docs/explanation/` so all
  sections match the `cli/` and `engine/` architecture after `v0.5.0`.
