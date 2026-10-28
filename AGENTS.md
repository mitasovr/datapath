# Repository instructions

## Mandatory skill usage

- Use `$project-task-tracker` for every repository work request, including
  analysis, implementation, documentation, review, and runtime operations.
- Select and announce the task before substantive work, and keep its journal
  state current throughout the request.

## Language

- All repository file contents must be written in English.
- Do not add Russian or other non-English prose to source code, configuration, documentation, examples, tests, comments, commit-ready artifacts, or generated templates.
- User-facing conversation may use the user's language, but text written to repository files must remain English.
- Preserve external identifiers or source data in another language only when they are required verbatim for interoperability or a test fixture. Document the reason in English next to the exception.

## Repository layout

- Keep repository-level documentation in `/docs`.
- Keep all frontend Node.js workspace files under `/runtime/frontend`; the repository root is not a pnpm workspace.
- Keep user-project examples under `/examples` and runtime implementation under `/runtime`.

## Project task tracking

- Follow the mandatory `$project-task-tracker` workflow and
  `/docs/15-project-task-tracker.md`.
