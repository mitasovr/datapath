# Repository instructions

## Mandatory skill usage

- Use `$project-task-tracker` for every repository work request, including
  analysis, implementation, documentation, review, and runtime operations.
- Select and announce the task before substantive work, and keep its journal
  state current throughout the request.

- Use [$airbyte-declarative-connector](.agents/skills/airbyte-declarative-connector/SKILL.md)
  before designing, implementing, updating, or reviewing a declarative Airbyte
  HTTP API source connector, including prose-only designs and YAML manifests.
  Apply its guidance on API behavior, pagination, incremental state, and
  verification.

## Resource UI authoring

- For any resource UI request, use [$create-react-resource-ui](.agents/skills/create-react-resource-ui/SKILL.md)
  before choosing the implementation, even if the request never mentions React.
  This includes dashboards, tables, forms, charts, games and changes to existing UI.
- Build all new screens and interactions in React inside `ResourceWorker`.
  Interface JSON only mounts the worker and references its assets. Existing
  declarative interfaces remain supported for compatibility. Do not copy or
  extend their component trees, mix in built-in widgets, or migrate unrelated UI.
- Use a plain `<a href>` for user navigation to another registered resource root. Keep `location` and `history` writes within the current resource prefix. See [resource location](docs/24-resource-ui.md#resource-location).
- Check [React capabilities and limits](docs/24-resource-ui.md#react-capabilities)
  before promising behavior. When limited, tell the resource author promptly
  what fails, why, what remains possible and what would require runtime work.
  Report the gap again at handoff. Never silently omit a feature, substitute
  legacy UI, weaken isolation or change the runtime to bypass a limit.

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

Keep data and service configuration declarative. The resource UI directory
contains React source (JSX/TSX), imported UI modules, styles and built
ResourceWorker assets. This exception does not cover shell scripts, Python,
build tools, test runners or unrelated programs. Put executable verification in
repository-level test infrastructure. When a resource invariant cannot be
expressed with the installed declaration vocabulary, discuss the missing
declarative test capability as separate scope instead of embedding a script.

## Repository layout

- Keep repository-level documentation in `/docs`.
- Keep all frontend Node.js workspace files under `/runtime/frontend`; the repository root is not a pnpm workspace.
- Keep user-project examples under `/examples` and runtime implementation under `/runtime`.

## Local runtime operations

- Operate a single local Datapath instance by default. For this repository,
  use `local` bound to the consolidated project in `examples/ui-vega`. Keep other
  instances stopped. A second instance, including a test or watcher candidate,
  requires explicit user authorization. Keep automatic candidate promotion
  disabled on `local`; apply changes by restarting that same instance when needed.
- Reuse a healthy, running instance bound to the target project by default,
  including for verification. Discover candidates with
  `datapath instances list --json` and confirm the selected binding and endpoint
  with `datapath status --instance <name> --json`.
- Honor an explicit instance selection. If several healthy instances fit and
  the task context does not identify one, ask which to use. If none fits,
  report that before starting anything. Start an additional instance, including
  a temporary test instance, only with explicit user authorization. If a check
  needs isolation from live data, ask before running it in a separate instance.
- Use `datapath status` as the authoritative, read-only runtime check before
  starting, stopping, restarting, or repairing a local instance.
- Investigate diagnostics before changing the lifecycle of an instance in
  `unknown` or `degraded` state. A healthy, reachable `local` may be restarted
  to apply or verify changes without separate confirmation.
- A sandbox connection failure, Docker permission error, or empty Compose
  service list is inconclusive on its own and must not be treated as proof that
  the host runtime is stopped.

## Project task tracking

- Follow the mandatory `$project-task-tracker` workflow and
  `/docs/15-project-task-tracker.md`.
