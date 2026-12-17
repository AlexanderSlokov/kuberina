# RFC-0002: Unified Go CLI, Go verifier port, and ASD-STE100 naming

**Status:** Accepted — 2026-12-17
**Decider:** Founder (@AleksandrSlokov)
**Affects:** `forge/` → `cli/`, `solver/` → `engine/`, `inspector/` (removed after parity),
`bench/alibaba/`, `Makefile`, `README.md`, `ROADMAP.md`, `AGENTS.md`,
`docs/references/ir-v1.md`, issue [#30](https://github.com/AlexanderSlokov/kuberina/issues/30)

## Summary

This RFC proposes three connected changes to the Kuberina toolchain:

1. **Make one Go binary the single user-facing CLI.** External users and CI pipelines use
   the Go binary for all operational tasks: input conversion, constraint verification,
   HTML report generation, and manifest output.
1. **Keep the Rust binary strictly as an IR optimization engine.** The Rust binary reads
   Kuberina IR documents, runs the optimization algorithms, and writes the placement
   result. It does not handle Kubernetes manifests, HTML reports, or external integrations.
1. **Port `inspector` from Python to Go and rename components by ASD-STE100 rules.** Move
   independent verification into the Go CLI. Replace metaphorical or ambiguous binary
   names, subcommands, and flags with literal ASD-STE100 names.

This document records verified facts from the repository, defines the technical constraints
of the Go port, and tracks open design decisions (`D-1` through `D-7`) during the
interview with the Founder.

## Current state of the repository

### Three runtimes for one user workflow

To convert manifests, calculate a placement, verify the placement, and write pinned
manifests today, an operator needs three runtimes (Go, Rust, and Python with `uv` and
`PyYAML`):

| Directory | Binary or script | Language | Current command | Function |
|---|---|---|---|---|
| `forge/` | `bin/kuberina-forge` | Go | `kuberina-forge in` | Convert Kubernetes manifests to IR v1 |
| `forge/` | `bin/kuberina-forge` | Go | `kuberina-forge out` | Add required `nodeAffinity` from a blueprint to manifests |
| `solver/` | `kuberina-solver` | Rust | `kuberina-solver plan` | Read IR v1, run FFD/BFD + GA, write `kuberina_solution.yaml` |
| `inspector/` | `inspector/inspector.py` | Python | `python inspector/inspector.py` | Re-check constraints from IR v1 and render an HTML heatmap |

`bench/` (testdata generators, Alibaba trace adapter, LP lower-bound proof) and
`research/` (initial Python prototype) also use Python, but operators do not run them in
deployment workflows.

### Naming inconsistencies found in the codebase

1. **Metaphorical component names:** `forge` is a blacksmith metaphor. Maritime terms
   (`Ballast Water`, `Stowage Plan`) appear in `solver/src/main.rs` console output.
   ASD-STE100 requires literal technical words and one term for each concept.
1. **Prepositions used as command names:** `kuberina-forge in` and `kuberina-forge out`
   use prepositions instead of imperative verbs.
1. **Conflicting binary identity:** `CHANGELOG.md` (v0.3.0) states that the bare name
   `kuberina` is reserved for the Go CLI, while `solver/Cargo.toml` builds
   `kuberina-solver`. However, `solver/src/main.rs:36` still declares
   `#[command(name = "kuberina")]` in `clap`.
1. **Three names for one artifact:** The placement output document has `kind: Blueprint`
   in IR v1 (`docs/references/ir-v1.md` §4). `kuberina-forge out` reads `--blueprint`.
   `inspector.py` reads `--solution`. `kuberina-solver plan` always writes to a hardcoded
   file path `kuberina_solution.yaml` in the current directory (`solver/src/main.rs:667`)
   and has no `--out` flag.
1. **Narrow scope of issue #30:** Issue #30 proposed renaming `kuberina-forge` to
   `kuberina-manifest`. If the Go binary also verifies placements, renders HTML reports,
   and later converts non-Kubernetes targets (Phase 2: Proxmox, Nomad, Slurm), the name
   `kuberina-manifest` is too narrow.

### Inventory of `inspector/` for the Go port

`inspector/` contains 898 lines of Python across five files (excluding tests):

| File | Lines | Responsibility |
|---|---|---|
| `inspector/inspector.py` | 441 | CLI flags, Phase 0 DaemonSet subtraction, 8-dimension capacity and `nodeSelector` checks, console report, and ~250 lines of embedded HTML/CSS heatmap template |
| `inspector/ir_workloads.py` | 162 | Flatten nested `disk` and `network` resource blocks, unroll `replicas` (`name-0` vs `name-0003`), validate `gpuMilli`, resolve `affinity` and `antiAffinity` targets |
| `inspector/admission_check.py` | 154 | Check exact Pod accounting (`solution` XOR `unplaced`), report GPU allocation, verify `in-order` admission against `arrival` ranks |
| `inspector/gpu_device_check.py` | 95 | Exhaustive memoized depth-first search over sorted per-device milli-GPU states |
| `inspector/affinity_check.py` | 46 | Count unmet Pod affinity rules and co-located anti-affinity pairs with Kubernetes semantics |

### Technical details the Go verifier port must preserve

1. **Zero shared code with the Rust solver.** `PAPER.md` (§4.1) relies on independent
   verification: the verifier shares zero code with `solver/`. A Go verifier in the Go
   module still shares zero code with the Rust solver.
1. **Omitted capacity dimensions vs zero capacity.** In `forge/internal/ir/ir.go`, fields
   in `Resources` are `float64`. In Go, an omitted YAML field decodes to `0.0`. In IR v1,
   an omitted capacity dimension on a `Node` means *unconstrained* (`+Inf`), while an
   explicit `0` means zero capacity. The Go verifier (or `internal/ir`) must distinguish
   absent node dimensions from `0.0`.
1. **`arrival` field in Go IR types.** `forge/internal/ir/ir.go` does not currently
   include `Arrival *int` on `Pod`, because Kubernetes manifests have no `arrival` field.
   The Go verifier must read `arrival` to verify `--admission in-order` blueprints from
   trace benchmarks.
1. **Kubernetes quantity strings in IR files.** `inspector/ir_workloads.py:16` rejects
   quantity strings such as `256Mi` because it calls `float(value)`. `forge/internal/quantity`
   already parses Kubernetes quantity notation, so the Go port can accept full IR v1
   quantities.
1. **Exact GPU device search.** The solver uses a greedy best-fit heuristic for
   `gpuDevices`. The verifier must keep the exhaustive memoized search so it accepts every
   valid device assignment.
1. **Proof-of-work sequence for `PAPER.md`.** Per `AGENTS.md`, `docs/references/PAPER.md`
   describes the repository as it exists today. Do not edit `PAPER.md` until the Go
   verifier passes parity tests on MSC Irina and all 20 recorded Alibaba blueprints.

## ASD-STE100 naming rules applied to CLI design

ASD-STE100 principles give clear rules for software interfaces:

- **One word, one meaning:** Use one noun for each artifact across IR `kind`, CLI flags,
  file names, and documentation.
- **Imperative verbs for actions:** Name every subcommand with an active imperative verb
  that states what the command does (for example, `convert`, `verify`, `apply`, `solve`),
  not prepositions (`in`, `out`) or metaphors (`forge`).
- **Literal component names:** Name each binary for its role in the architecture.
- **No domain metaphors in CLI output:** Replace maritime phrases in stdout/stderr with
  direct technical terms.

## Open decisions (Founder interview log)

### D-1: Scope of the Go binary vs the Rust binary

**Status:** Decided (2026-12-17)

**Question:** How do users run the Rust engine in daily operation?

- **Option A (Go orchestrates everything, Rust is a pure backend binary):** Users run only
  the Go binary. In addition to conversion, verification, and manifest output, the Go
  binary has a subcommand that invokes the Rust binary in the background (through a local
  subprocess today, and through gRPC in Phase 2). Advanced users and benchmark scripts can
  still invoke the Rust binary directly on IR files.
- **Option B (Strict pipeline of standalone commands, no subprocess call):** The Go binary
  never executes the Rust binary.

**Founder decision:** **Option A.** Follow the `docker` CLI / Docker Engine split. Users
and CI jobs talk only to `kuberina` (the Go CLI) for every operation. `kuberina` delegates
combinatorial optimization to `kuberina-engine` (the Rust binary).

---

### D-2: Names of the Go binary, the Rust binary, and repository directories

**Status:** Decided (2026-12-17)

**Question:** Which ASD-STE100 names identify the two binaries and their source folders?

| Role | Old name & path | New binary name | New directory |
|---|---|---|---|
| User-facing Go CLI | `kuberina-forge` (`forge/`) | `kuberina` | `cli/` |
| Rust IR optimization core | `kuberina-solver` (`solver/`) | `kuberina-engine` | `engine/` |

**Founder decision:** **Accepted.** The Go CLI is `kuberina` (`cli/`). The Rust core is
`kuberina-engine` (`engine/`). This supersedes issue
[#30](https://github.com/AlexanderSlokov/kuberina/issues/30) (`kuberina-manifest`).

---

### D-3: Subcommand verbs on `kuberina` and `kuberina-engine`

**Status:** Decided (2026-12-17)

**Question:** Which ASD-STE100 imperative verbs replace `in`, `out`, `inspector.py`, and
`plan`?

*ASD-STE100 constraints:*
- **One word, one part of speech:** Do not use the same word as both a noun and a verb.
- **Approved simple verbs:** ASD-STE100 uses `check`, `convert`, `solve`, and `render`.
- **No `apply` ambiguity:** In Kubernetes, `kubectl apply` writes to a live cluster. Under
  [ADR-0001](../adr/0001-go-component-is-a-cli.md), `kuberina` never writes to a live
  cluster.

Command surface for `kuberina` (Go CLI):

| Step | Old command | New STE100 command | Behavior |
|---|---|---|---|
| 1. Manifests → IR | `kuberina-forge in` | `kuberina convert` | Writes `infra.yaml` and `workloads.yaml` |
| 2. IR → Blueprint | `kuberina-solver plan` | `kuberina solve` | Runs `kuberina-engine`, then runs the independent Go `check` pass automatically by default |
| 3. Check constraints & HTML | `python inspector.py` | `kuberina check` | Independently checks IR + `blueprint.yaml`; optional `--html` writes the heatmap dashboard |
| 4. Blueprint + Manifests → files | `kuberina-forge out` | `kuberina render` | Writes manifests with required `nodeAffinity` to a local folder |

**Founder decision:**
1. **Accepted the four commands above (`convert`, `solve`, `check`, `render`).**
1. **`kuberina solve` runs `check` automatically after `kuberina-engine` finishes.**
   Operators get independent verification by default without typing a second command. If
   the engine output fails verification, `kuberina solve` exits with an error.
1. **No single all-in-one command from raw manifests to rendered manifests.** Following
   the Terraform workflow (`plan` before `apply`) and [ADR-0001](../adr/0001-go-component-is-a-cli.md),
   `kuberina` stops at `blueprint.yaml` so teams examine the blueprint before running
   `kuberina render`.
1. **`kuberina-engine` has no subcommands.** It does one job and takes flat CLI flags:
   `kuberina-engine --infra <file> --workloads <file> --out <file> [options]`.

---

### D-4: Single noun for the placement output artifact and flags

**Status:** Decided (2026-12-17)

**Question:** Today the repository calls the placement output a `Blueprint`
(`kind: Blueprint`, `--blueprint`), a `solution` (`--solution`, `kuberina_solution.yaml`),
and a `plan` (`kuberina-solver plan`). Which single ASD-STE100 noun should Kuberina use
everywhere?

**Founder decision:** **`blueprint`.** Keep `kind: Blueprint` in IR v1. Use `--blueprint`
on `kuberina check` and `kuberina render`. Add `--out` (default `blueprint.yaml`) on
`kuberina solve` and `kuberina-engine`. Remove `--solution` and the hardcoded
`kuberina_solution.yaml` file name.

---

### D-5: Code sharing boundary inside the Go module

**Status:** Decided (2026-12-17)

**Question:** The Go verifier (`kuberina check`) shares zero code with `kuberina-engine`
(Rust). Inside the Go module (`cli/`), how much code may the verifier share with the
manifest converter?

- **Option A (Share passive `internal/ir` types and `internal/quantity`, isolate
  `internal/check` logic):** One strict Go IR parser (`KnownFields(true)`) reads IR v1
  with dedicated schema conformance tests against `docs/references/ir-v1.md`. All
  constraint checks (Phase 0 deduction, 8-dimension capacity, selectors, exhaustive GPU
  device DFS, affinity, admission) live in an isolated `internal/check` package.
- **Option B (Separate IR reader inside `internal/check`):** `internal/check` decodes raw
  YAML into its own structs so a struct-tag defect in `internal/ir` cannot affect both
  `convert` and `check`.

**Founder decision:** **Option A**, with correctness prioritized: `internal/ir` must
distinguish omitted node capacity dimensions (unconstrained) from explicit `0.0`, accept
full IR v1 quantity strings, and carry dedicated schema unit tests against `ir-v1.md`.

---

### D-6: Lifecycle of Python `inspector/` and helper binaries

**Status:** Decided (2026-12-17)

**Question:**

1. Once `kuberina check` matches Python `inspector` on MSC Irina, the 16 Alibaba
   consolidation blueprints, and the 20 Alibaba overload blueprints, should we delete
   `inspector/`?
1. Where should `forge/cmd/alibaba-tune-sequence` live?

**Founder decision:**
1. **Delete `inspector/` after parity verification passes.** End users do not need Python
   or `uv` to run Kuberina. Python stays only in `bench/` and `research/`.
1. **Move `alibaba-tune-sequence` to `bench/alibaba/`.** Keep `cli/` exclusively for the
   user-facing `kuberina` product CLI.

---

### D-7: ASD-STE100 standard for all CLI output, logs, and docstrings

**Status:** Decided (2026-12-17)

**Question:** Should we rewrite user-facing stdout/stderr messages in both binaries to
ASD-STE100 plain text?

**Founder decision:** **Yes — across all software text outputs.** Every string that
`kuberina` and `kuberina-engine` emit or expose — including CLI stdout results, stderr
errors and warnings, structured logs, `--help` strings, docstrings, blueprint YAML banner
comments, and HTML report labels — must follow **ASD-STE100 Simplified Technical
English**. Maritime analogies (`MSC Irina`, holds, cargo, stowage, ballast) are isolated
strictly to `README.md` and `docs/references/PAPER.md`.

## Target architecture and command specification

### Component layout

| Path | Artifact | Language | Responsibility |
|---|---|---|---|
| `cli/` | `bin/kuberina` | Go | Single user-facing CLI: `convert`, `solve`, `check`, `render` |
| `engine/` | `kuberina-engine` | Rust | Pure IR v1 optimization engine (IR in → `blueprint.yaml` out) |
| `bench/` | Benchmark tools (incl. `bench/alibaba/cmd/alibaba-tune-sequence`) | Python + Go | Testdata generation, Alibaba trace tools, LP optimality bounds |
| `research/` | `kuberina-poc` | Python | Historical Python prototype of the 3-phase algorithm |

### Target CLI commands

1. **Convert manifests to Kuberina IR:**
   ```shell
   kuberina convert --out-infra infra.yaml --out-workloads workloads.yaml ./k8s nodes.yaml
   helm template ./chart | kuberina convert --out-workloads workloads.yaml -
   ```
1. **Solve IR and automatically check the resulting blueprint:**
   ```shell
   kuberina solve --infra infra.yaml --workloads workloads.yaml --out blueprint.yaml
   ```
   `kuberina solve` runs `kuberina-engine` (located through `--engine`, `KUBERINA_ENGINE`,
   the sibling directory of the `kuberina` executable, or `PATH`) and immediately runs the
   independent Go `check` pass on `blueprint.yaml`.
1. **Check an existing blueprint and optionally write an HTML heatmap:**
   ```shell
   kuberina check --infra infra.yaml --workloads workloads.yaml --blueprint blueprint.yaml --html dashboard.html
   ```
1. **Render manifests with required `nodeAffinity` from an approved blueprint:**
   ```shell
   kuberina render --blueprint blueprint.yaml --out ./planned ./k8s
   ```
1. **Direct engine invocation (for benchmarks and internal use):**
   ```shell
   kuberina-engine --infra infra.yaml --workloads workloads.yaml --out blueprint.yaml [--headroom 20] [--admission free|in-order] [--no-ga] [--no-repair]
   ```

### Planned implementation order (recorded in `BACKLOG.md`)

1. **`B-3` — Move benchmark helper:** Move `forge/cmd/alibaba-tune-sequence` into
   `bench/alibaba/cmd/alibaba-tune-sequence` while keeping the built binary at
   `bin/alibaba-tune-sequence`.
1. **`E-1` — Rename `solver/` → `engine/` (`kuberina-engine`):** Remove the `plan`
   subcommand, add `--out` (default `blueprint.yaml`), rewrite all Rust CLI strings,
   `--help` text, blueprint YAML banners, and docstrings to ASD-STE100, and update
   `Makefile` and `bench/` paths (`solver/` → `engine/`, `kuberina_solution.yaml` →
   `blueprint.yaml`).
1. **`C-1` — Rename `forge/` → `cli/` (`bin/kuberina`) first:** Rename `in` → `convert`
   and `out` → `render` (`--blueprint`) and rewrite existing Go CLI strings to ASD-STE100
   *before* adding new Go packages, so import paths (`.../cli/internal/...`) are written
   once.
1. **`C-2` — Extend `cli/internal/ir`:** Distinguish omitted unconstrained node capacities
   from `0.0`, add `arrival` on `Pod`, accept full IR v1 quantity strings, and lock schema
   conformance with golden tests against `docs/references/ir-v1.md`.
1. **`C-3` — Build `cli/internal/check` and `kuberina check`:** Port Phase 0 deduction,
   8-dimension capacity, `nodeSelector`, exhaustive GPU device search, affinity counting,
   admission checks, and ASD-STE100 HTML heatmap generation to Go.
1. **`C-4` — Verify parity and delete Python `inspector/`:** Prove identical verdicts and
   violation counts across MSC Irina and all 36 recorded Alibaba blueprints
   (`exp1-consolidation` and `exp2-overload`), switch `bench/alibaba/*_eval.py` and
   `Makefile` to `bin/kuberina check`, and delete `inspector/`.
1. **`C-5` — Add `kuberina solve`:** Invoke `kuberina-engine` and run `cli/internal/check`
   automatically on the resulting `blueprint.yaml`.
1. **`D-5` — Update user documentation:** Update `README.md`,
   `docs/tutorials/plan-your-first-cluster.md`, `docs/references/ir-v1.md`, and ADRs.
1. **`P-2` — Update `docs/references/PAPER.md` last:** Update toolchain names and
   `fig_pipeline.py` only after every step above passes `make test`.
