# Repository instructions

## Mandatory skill usage

- Use `$project-task-tracker` for every repository work request, including
  analysis, implementation, documentation, review, and runtime operations.
- Select and announce the task before substantive work, and keep its journal
  state current throughout the request.

## Test-driven development

Use TDD for every development task in every session:

1. Add a concrete `Test plan` to the task description before `status = in_progress`.
   Name the scenarios, observable outcomes, boundary cases, and regression
   coverage.
2. Write the tests before production code.
3. Run the new or changed tests and record the expected failing result. A test
   may already pass only when it protects existing behavior; record why no red
   result is possible.
4. Implement the smallest production change needed to make the tests pass.
5. Run the focused tests and relevant regression suites before verification.

Documentation, investigation, and operational tasks still require a written
test plan with executable verification checks. Do not invent unit tests where
they cannot provide value.

TDD does not permit executable files inside Datapath resources. Keep
`.datapath/resources/**` strictly declarative: no shell, Python, JavaScript,
TypeScript, test runners, or helper programs. Put executable verification in
repository-level test infrastructure. When a resource invariant cannot be
expressed with the installed declaration vocabulary, discuss the missing
declarative test capability as separate scope instead of embedding a script.

## Language

- All repository file contents must be written in English.
- Do not add Russian or other non-English prose to source code, configuration, documentation, examples, tests, comments, commit-ready artifacts, or generated templates.
- User-facing conversation may use the user's language, but text written to repository files must remain English.
- Preserve external identifiers or source data in another language only when they are required verbatim for interoperability or a test fixture. Document the reason in English next to the exception.

## Repository layout

- Keep repository-level documentation in `/docs`.
- Keep all frontend Node.js workspace files under `/runtime/frontend`; the repository root is not a pnpm workspace.
- Keep user-project examples under `/examples` and runtime implementation under `/runtime`.

## Local runtime operations

- Use `datapath status` as the authoritative, read-only runtime check before
  starting, stopping, restarting, or repairing a local instance.
- Do not run `datapath start`, `datapath stop`, or `datapath restart` when the
  reported state is `unknown` or `degraded`, or when the configured endpoint is
  already reachable. Investigate the reported diagnostics first.
- A sandbox connection failure, Docker permission error, or empty Compose
  service list is inconclusive on its own and must not be treated as proof that
  the host runtime is stopped.

## Project task tracking

- Follow the mandatory `$project-task-tracker` workflow and
  `/docs/15-project-task-tracker.md`.
