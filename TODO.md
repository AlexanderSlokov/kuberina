# TODO

This page tells the Founder and the next agent what to do next on the branch
`24-challenge-alibaba`. The branch is for
[issue #24](https://github.com/AlexanderSlokov/kuberina/issues/24).

> [!IMPORTANT]
> The goal of #24 is one comparison. For each seed of the Alibaba GPU trace, Kuberina
> plans the full snapshot in one run. Compare that result with the published FGD result
> of Alibaba for the same seed. Do no other work for #24.

To use this page, find your section. Start at its first item. When an item is complete,
remove it. When `BACKLOG.md` contains an item, remove it from this page. Updated
2026-11-28.

The [plan for #24](docs/plans/benchmarks/alibaba-gpu-v2023/00_plan.md) is the plan of
record. Its *Progress* table shows the status of each stage. Its section 8 lists the
decisions of the Founder. `BACKLOG.md` gives the files and the "done when" condition of
each task.

## Terms

This table gives the terms that this page uses:

| Term | Meaning |
|---|---|
| _Snapshot_ | The full set of Pods of one seed, at 130% of the GPU capacity. Kuberina plans a snapshot in one run. |
| _Walk_ | The in-order placement of the solver. It takes the Pods in arrival sequence. It puts each Pod on the node that fits it best. |
| _Free admission_ | The solver can select any set of Pods to place. Set it with `--admission free`. Kuberina uses it on the snapshot. |
| _First-fit decreasing (FFD)_ | A different placement of the solver. It places the large Pods first. |
| _Genetic algorithm (GA)_ | The search phase of the solver. It starts after the walk or after FFD. |
| _Fragmentation Gradient Descent (FGD)_ | The scheduling policy that Alibaba published with the trace. Kuberina is compared with it. |
| _E3 to E5_ | The experiments of #24. The plan defines them in Stage 6. |
| _MSC Irina_ | The benchmark cluster of Kuberina. It has 620 nodes and 2,714 Pods. |

## For the Founder

These tasks belong to the Founder. Agents prepare material for them. Agents do not make
these decisions.

1. **Discuss and complete
   [RFC-0001](docs/explanation/rfc/0001-chia-tang-va-lo-trinh-thay-doi.md).** The RFC is
   in Vietnamese. It records the ideas of 2026-11-06:
    - Divide the problem into tiers, as stowage planning does.
    - Keep the algorithm of the second tier open.
    - Plan the sequence of workload changes.

   Its section *Câu hỏi mở* lists the open questions. After this discussion, the RFC goes
   into `ROADMAP.md`.
1. **Decide on crossover.** After X-8, uniform crossover breaches capacity in 135 to 160
   of 300 trials. Place, move, and swap breach capacity in 0 trials
   (`2026-11-08-ga-moves-within-capacity.md`, at `7da3068`).
1. **Decide on [#28](https://github.com/AlexanderSlokov/kuberina/issues/28).** It blocks
   [#29](https://github.com/AlexanderSlokov/kuberina/issues/29) (`--pack-memory-by`) and
   [#30](https://github.com/AlexanderSlokov/kuberina/issues/30) (`kuberina-manifest`).
1. **Decide on three sets of derived files:**
    - `docs/references/PAPER.pdf` is from 2026-07-26. `PAPER.md` changed after that date.
      No document has a link to the PDF. Make the PDF again, or remove it.
    - The command `make research-generate-testdata` makes
      `research/testdata/irina_*.yaml`. The `full-pipeline` target also makes it. It is
      different from the copy of the solver. Keep it, or make it only when necessary.
    - The `*.out` rule in `.gitignore` also hides six small raw files in
      `docs/plans/benchmarks/alibaba-gpu-v2023/x1-seed42/`. Add an exception to keep them
      as evidence, or do not keep them.

## For the next agent

On 2026-11-28, the Founder limited #24 to the snapshot (plan, decisions 15 to 17):

- For each seed, Kuberina plans the full snapshot in one run with `--admission free`.
- The result is compared with the published FGD allocation for that seed. The plan gives
  the ten published figures in §4, Stage 6.
- Do not use the simulator to get an FGD result. Alibaba published the FGD results. FGD
  placed the same Pods one at a time, as they arrived.
- The simulator runs FGD cells only to make the snapshots that are missing.
- Do not make more runs in arrival sequence.
- The GA stays in the solver.

Do these tasks in sequence:

1. **Run the six FGD simulator cells for seeds 46 to 51 in the background.** They take
   approximately 2.3 hours, with two cells at a time on 4 vCPU. Run them from `fgd-sim/`:

    ```shell
    cd fgd-sim && export PATH=$PWD/.venv/bin:$HOME/sdk/go1.26.1/bin:$PATH GODEBUG=randseednop=0
    R=../docs/plans/benchmarks/alibaba-gpu-v2023/x6-simulator
    taskset -c 0-3 xargs -d '\n' -P 2 -I{} $R/run_cell.sh {} $PWD $(realpath $R) < $R/cells_remaining.sh
    ```

    When a cell is complete, it adds a line to `cells_seeds43-51.time`. It copies its
    output to `x6-simulator/seed<N>/06-FGD/`. Seeds 42 to 45 have logs already.
1. **Start the snapshot driver at the same time as the cells.** It runs seeds 42 to 51 in
   sequence. For each seed, it waits for the FGD cell. Then it runs these steps:
    1. The adapter.
    1. The snapshot solve.
    1. The inspector.
    1. `bench/alibaba/rejection_metrics.py`.

   Use this command:

    ```shell
    taskset -c 4-7 docs/plans/benchmarks/alibaba-gpu-v2023/x6/run_all_seeds.sh <work-dir>
    ```

    where `<work-dir>` is a scratch directory for blueprints and dashboards.

   One solve takes approximately 35 minutes on 4 vCPU. Thus, seeds 43 to 51 take
   approximately 5.3 hours. Seed 42 uses the blueprint in `x10-seed42/` again. On
   2026-11-28, its adapter run gave the recorded hashes. The results go to `x6/seed<N>/`
   and `x6/progress.txt`.
1. **Write the session record for E3 and E4.** Include these items:
    - The GPU allocation of each seed, and the published FGD figure from plan §4, Stage 6.
    - The mean and the standard deviation.
    - The Pods that Kuberina did not place.
    - The inspector results.
    - The wall clock.

   Then update the progress table of the plan, `BACKLOG.md`, and `CHANGELOG.md`.
## Later, outside #24

Do these tasks after #24 is complete:

- **MSC Irina checks of `2026-11-08-ga-moves-within-capacity.md`:** Run the inspector on
  the full-packing blueprint of MSC Irina. Run the MSC Irina solve with `--headroom 20`
  and the GA.
- **S-1:** Open a GitHub issue. Then change affinity targets and spread groups to indices
  one time, when the solver loads the input. The example
  `solver/examples/fitness_timing.rs` measures the cost.
- **K-2:** Make topology spread read `topology.kubernetes.io/zone`. At this time, topology
  spread does not read it.
- **P-1:** Correct section 7 of the paper with the MSC Irina results of `096177e`. Then
  close [issue #26](https://github.com/AlexanderSlokov/kuberina/issues/26).
- **Research parser:** `research/src/kuberina/parser.py` does not read `gpuDevices`,
  `gpuMilli`, or `arrival`. But `docs/references/ir-v1.md` lists it as an
  implementation. Update the parser. Alternatively, write in the specification that the
  parser covers only the fields that existed before X-3.
- **User documentation:** `README.md` has one bullet for shared GPUs and one bullet for
  admission. Write a how-to guide for each in `docs/how-to/`.

## Before you continue

These facts can save time on this branch.

### Run the tests

Go is not on the default `PATH`. To run all tests, use this command:

```shell
PATH=$HOME/sdk/go1.26.1/bin:$PATH make test
```

Run `black` only on the files that you changed. If you run it on all of `bench/tests`, it
changes the format of files that are not related to your change.

### Check the solver for regressions

MSC Irina is the regression check for each solver change. Run the solver without
`--admission`. The FFD seed fitness must be 1,587,653.1260 for full packing and
2,311,466.1293 with `--headroom 20`. The solver shows this line in less than 90 seconds.

### Stop a background solver

To stop a background solver, use its process ID. Do not use `pkill -f kuberina-solver`.
That command also finds the shell that runs the solver, and it stops that shell. In
`zsh`, do not use `grep -m1 <pattern> <(tail -f <log>)` to wait for a line. That command
waits for `tail` to stop, and the solver continues to run.

### Get the trace

The trace CSV files are not in the repository. The command `make bench-alibaba-fetch`
downloads them at the pinned commit into `bench/alibaba/data/`. Git ignores that folder.
The experiments use only arrivals. The script of the simulator removes the
`deletion_time` column of the trace (`2026-10-31-fgd-simulator-calibration.md`).

### Rebuild the simulator

On 2026-11-28, the simulator is in `fgd-sim/` at the root of the repository. Git ignores
that folder. Its Python environment is in `fgd-sim/.venv`. The prepared trace is in
`fgd-sim/data/openb_pod_list_default/`. If the folder is missing, use these commands from
X-1 to build it again:

```shell
git clone https://github.com/hkust-adsl/kubernetes-scheduler-simulator.git fgd-sim
git -C fgd-sim checkout 8f3d6417353c5083c6d56617f255fadd8dc306bc
cd fgd-sim && PATH=$HOME/sdk/go1.26.1/bin:$PATH make
uv venv --python 3.10 .venv && VIRTUAL_ENV=.venv uv pip install -r requirements.txt
```

To prepare the trace and run cells, follow `2026-10-31-fgd-simulator-calibration.md`.
The command file is `docs/plans/benchmarks/alibaba-gpu-v2023/x1-seed42/cells_seed42.sh`.
Set `GODEBUG=randseednop=0`.

One cell uses 2.4 to 3.2 GB of RAM. If three cells run in parallel, the memory that stays
is not sufficient for a solver run. When a solver runs, run a maximum of two cells.

## Completed

This table lists the completed work. Each row gives the commit that delivered or measured
the work. It also gives the session record in `docs/references/sessions/`.

| Item | Result | Commit | Record |
|---|---|---|---|
| X-1 | The FGD simulator gives the published seed-42 figures | `0e30c94` | `2026-10-31-fgd-simulator-calibration.md` |
| K-3 | Affinity rules go to the solver. The inspector checks them. MSC Irina uses IR v1. | `096177e` | `2026-11-01-irina-with-affinity.md` |
| X-2 | The trace adapter `bench/alibaba/` writes seed 42 as IR: 1,213 nodes, 10,866 Pods, 8,075,080 milli-GPU | `df5895e` | `2026-11-01-alibaba-trace-adapter.md` |
| X-3 | `gpuDevices` and `gpuMilli` check the GPUs one device at a time | `e6acca3` | `2026-11-01-per-device-gpu.md` |
| X-4 | `arrival`, `unplaced:`, and `--admission in-order` or `free` | `cfee303` | `2026-11-01-admission.md` |
| S-2 | Fragmentation and the walk count stranded GPU. The seed-42 weights are 2,328 for each Pod and 46,560 for each GPU. Free admission has a trade move. `--no-ga` exists. | `112be75` | `2026-11-03-objective-weights.md` |
| X-5 | One seed-42 solve takes 14.62 s for the walk, 196.42 s with the GA, and 1,313.81 s with free admission | `e5f520f` | `2026-11-03-alibaba-scale-check.md` |
| GA probe | Place, move, and swap breach capacity on a cluster that is almost full. The walk is better than Best-Fit because of its repair. | `99a4b8a` | `2026-11-06-free-ga-moves.md` |
| X-8, X-9 | GA moves stay in capacity. `--no-repair` gives 7,653 and 92.30% on seed 42. MSC Irina ends at 527 active nodes. | `7da3068` | `2026-11-08-ga-moves-within-capacity.md` |
| X-10 | Free admission from the walk ends 5.22% below the fitness of the walk, at 96.24% of the GPUs. The inspector found no violation. | `a342ec4` | `2026-11-27-free-admission-from-walk.md` |
| X-7 | In arrival sequence, the GA boundary is between 7,537 and 7,666 Pods. The walk with repair places 7,775. The Founder kept the GA (ADR-0003, amendment of 2026-11-28). | `a0028f0` | `2026-11-28-e1-cross-check-ga.md` |
