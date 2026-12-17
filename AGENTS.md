# Terms

- **Founder**: The person who makes the final decision on all topics. The GitHub name of
  the Founder is @AleksandrSlokov. To know who you talk to, compare the Git user name and
  email with the authors of the Git commits.

# Workflow instructions

- When the Founder gives a new idea, update `ROADMAP.md`.
- When the Founder accepts your plan, add its tasks to `BACKLOG.md`. Other AI agents can
  then do these tasks.
- When you complete a feature, a bug fix, or a different task, update `CHANGELOG.md`.

## Documentation flow

A change in Kuberina goes through these documents in this sequence:

1. `ROADMAP.md`: A new capability starts here. Attach it to a phase and to a target
   version. Each change goes from here to `BACKLOG.md`. Exception: a correction to an
   artifact that exists, for example an incorrect number or an old path.
1. `BACKLOG.md`: Divide each roadmap item into tasks here. For each task, write the files
   that it changes, the tasks that it depends on, and a "done when" condition. Put the
   tasks into groups by the artifact that they change. If a GitHub issue exists, add a
   link to it. The issue contains the discussion. The backlog item contains the plan of
   record.
1. `CHANGELOG.md`: When a backlog task is complete, remove it from `BACKLOG.md`. Then write
   the result under `[Unreleased]` in the Keep a Changelog format. These entries become
   the release notes without changes. Thus, keep each entry short: write what changed and
   why it is important.

## Documentation layout

The documents are in the `docs/` folder. They use the [Diátaxis](https://diataxis.fr/)
structure:

- `docs/tutorials/`: For learning. A beginner follows the steps to get a first result.
- `docs/how-to/`: For tasks. A user with experience does one specific task.
- `docs/references/`: For information. Facts to find: schemas, measured numbers, the
  paper, and session records.
- `docs/explanation/`: For understanding. Designs, ideas, and the reasons for them.

The `docs/plans/` folder contains implementation plans and raw benchmark console output.

## Session records

When a work session makes measurements, write them in
`docs/references/sessions/YYYY-MM-DD-<topic>.md` before the session ends. Examples of
measurements are a benchmark run, a comparison before and after a change, and a
reproduction of a defect.

In each session record, write these items:

- What you measured.
- The commit at which you measured it.
- The command that made the measurement.

`PAPER.md` uses these records as its source. Record the results that the run gave. Also
record the results that are worse than the previous results. A session record is
evidence. If evidence shows only improvements, it is not evidence.

Put raw console output in `docs/plans/benchmarks/`. The session record refers to it.

## Writing documentation and software text

- Write every `.md` file in ASD-STE100 Simplified Technical English.
- Write every string that the software shows or writes in ASD-STE100 Simplified Technical
  English. This rule applies to CLI stdout and stderr output, `--help` descriptions, log
  messages, docstrings, comments in generated files, and HTML report labels.
- Keep maritime analogies (`MSC Irina`, holds, cargo, stowage, ballast) only in
  `README.md` and `docs/references/PAPER.md`. Do not use maritime metaphors in source
  code output, CLI help, or other documents.

## Constraints

- Write every `.md` file and software string by the rules in
  [Writing documentation and software text](#writing-documentation-and-software-text).
- `docs/references/PAPER.md` must always agree with the proof of work: the current state
  of the repository, the test data, and the results. If a claim in the paper does not
  agree with the repository, the paper is incorrect. Open an issue to correct the paper.
  Do not change the repository to agree with the paper.

## Code style

- Functions: 4 to 20 lines. If a function is longer, divide it.
- Files: fewer than 500 lines. Divide a file by responsibility.
- Each function does one thing. Each module has one responsibility (single-responsibility
  principle).
- Names: specific and unique. Do not use `data`, `handler`, or `Manager`. Use names that
  give fewer than 5 `grep` results in the codebase.
- Types: explicit. Do not use `any` or `Dict`. Give types to each function.
- Do not duplicate code. Move shared logic into a function or a module.
- Use early returns. Do not use nested `if` statements. Use a maximum of 2 levels of
  indentation.
- Each exception message must include the incorrect value and the expected shape.

## Comments

- Keep your comments. Do not remove them when you refactor. They show the intent and the
  source of the code.
- Write why the code does a thing. Do not write what the code does. For example, do not
  write `// increment counter` above `i++`.
- Give each public function a docstring: its intent and one usage example.
- When a line exists because of a specific bug or an upstream constraint, refer to the
  issue number or the commit SHA.

## Tests

- One command runs all tests: `make test`.
- Each new function gets a test. Each bug fix gets a regression test.
- For external input and output (an API, a database, the file system), use named fake
  classes. Do not use inline stubs.
- Tests must be F.I.R.S.T: fast, independent, repeatable, self-validating, and timely.

## Dependencies

- Inject dependencies through a constructor or a parameter. Do not use a global value or
  an import for this.
- Put a thin interface around each third-party library. This project owns that
  interface.

## Structure

- Use the conventions of the framework, for example Rails, Django, or Next.js.
- Use small modules that have one function each. Do not make one large file that does
  many things.
- Use paths that agents and contributors can predict, for example
  `controller/model/view` or `src/lib/test`.

## Formatting

- Use the default formatter of the language: `cargo fmt`, `gofmt`, `prettier`, `black`,
  or `rubocop -A`. Do not discuss style more than this.

## Logging

- For logs for debugging or observability, use structured JSON.
- Use plain text only for command-line output that users read.
