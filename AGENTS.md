# Repository instructions

## Repository language

Write repository content in English, including UI text, accessibility labels,
errors, comments, documentation and tests. Use the user's language in the
conversation. Existing non-English strings do not override this rule.
Preserve user data and external identifiers. Check changed files and rebuilt
assets for unintended non-English text before staging.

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

- Use [$use-table-browser](.agents/skills/use-table-browser/SKILL.md) for all
  Table Browser changes, including catalog labels, provider names, navigation,
  access grants and changes prompted by a different resource.

## Resource isolation

Apply [resource independence](docs/05-resource-model.md#resource-independence)
to every resource change. Never adapt one resource's code to another
resource's identity, including in the reverse direction. Use shared public
contracts and authorized project bindings. Check for existing exceptions
in the affected code, test with a different peer and without the binding,
and inspect rebuilt assets. Stop and discuss a missing contract with the
user before extending it or adding a workaround.

## Journaled tables

For every table with history, including typed events, use the predefined
[dbt journal macros](docs/21-append-only-field-journals.md#required-approach-for-all-journaled-tables).
Check the driver and required semantics before implementation. If these
macros cannot solve the task for **any** reason, stop the affected work,
explain the gap and options, and obtain the human’s decision before proceeding.
Approval of a database or feature alone never authorizes a macro bypass,
a new deployment path, or a change to the shared contract.

## Persistent user actions

For any persistent user input, follow [user changes to source data](docs/21-append-only-field-journals.md#user-changes-to-source-data).
Append through Form API. Compute the current state from source tables and
journal events in a resource SQL model. Publish the result through Hasura.
Never join source and edit streams in the Worker or update source rows directly.

## Resource UI authoring

- For any resource UI request, use [$create-react-resource-ui](.agents/skills/create-react-resource-ui/SKILL.md)
  before choosing the implementation, even if the request never mentions React.
  This includes dashboards, tables, forms, charts, games and changes to existing UI.
- Render every interface in React inside `ResourceWorker`. Set `ui` directly in
  the resource’s `index.json` with `script` and optional `styles` paths relative
  to the resource directory. All routes share this UI. The renderer rejects component trees and declarative UI actions.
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
