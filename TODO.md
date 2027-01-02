# TODO

This file holds open decisions for the Founder before they become roadmap or backlog
items. When a decision becomes a task in [BACKLOG.md](BACKLOG.md), remove it from this
file. When an item is complete, remove it.

For active engineering tasks in dependency order, see [BACKLOG.md](BACKLOG.md). For
release milestones, see [ROADMAP.md](ROADMAP.md).

## For the Founder

No open Founder decisions.

## Resume state — `B-4` IEEE SMC 2027 Option B (`feat/v0.6.0-b4-cpsat`)

Equal `8`-thread full-cluster Alibaba `130%` overload sweep (`RAYON_NUM_THREADS=8` for
`kuberina-engine` and `--threads 8` for `POP + CP-SAT k=32, w=2, 300s`). All outputs
are saved in `docs/plans/benchmarks/b4-cpsat/exp2-test-seeds/`.

- **Completed and verified (`0` hard violations):** `seed43` and `seed44`.
- **Remaining:** `seed45`, `seed46`, `seed47`, `seed48`, `seed49`, `seed50`, `seed51`
  (~19 min per seed, ~2.2 hours total).
- **Resume command (WSL, from repository root):**

```bash
bash docs/plans/benchmarks/b4-cpsat/run_b4_exp2_option_b.sh
```

The script automatically skips any seed whose `comparison.json` already exists. After
`seed51` completes, compute `n = 9` mean ± SD and Wilcoxon signed-rank statistics and
update `docs/references/sessions/2027-01-01-b4-cpsat-baselines.md`.

## Future documentation ideas (not yet scheduled)

- Write task guides in `docs/how-to/` for fractional GPU sharing (`gpuDevices`,
  `gpuMilli`) and benchmark admission modes (`--admission`).
- Rewrite `docs/DESIGN.md` in ASD-STE100 and move it into `docs/explanation/` so all
  sections match the `cli/` and `engine/` architecture after `v0.5.0`.
