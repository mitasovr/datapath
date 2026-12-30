---
name: datapath-runtime
description: Build, validate, publish, update and troubleshoot Datapath resources with the installed datapath CLI. Use for Datapath apps, ResourceWorker UIs, managed DuckDB, SQLite forms, GraphQL and local instance management, including work outside the Datapath repository.
---

# Datapath runtime

For a request to create or publish a resource, start with
[Standalone CLI publishing](references/publishing.md). Work in the author's
workspace. Everything needed for the resource format is in this skill. No
Datapath checkout, runtime project access, Git remote or MCP server is required.
Use the installed CLI. Keep tests, dependencies and build helpers outside the
release directory. Never patch the host, generated metadata or instance state.

- **New resource** — choose the UI starter or the included writable example.
  Adapt it to the request. Build, test and validate. Publish only when the user
  requested or authorized deployment. That authorization suffices for the
  requested target and change.
- **Update** — obtain the author's source and its base revision. The management
  service exposes metadata and cannot reconstruct source files. Preserve local
  work and stop on a conflicting revision.
- **Data** — read [Resource authoring](references/resource-authoring.md)
  for storage, GraphQL, forms and testing. Omit storage for managed DuckDB
  models and seeds. Keep existing SQLite paths explicit. The included
  [pricing example](assets/pricing/index.json) contains the matching declarations
  and React source. Copy it before editing.
- **Troubleshooting** — use the publishing guide for management errors and
  [Runtime diagnostics](references/diagnostics.md) for instance problems.

## Resource UI policy

For every resource interface request, including tables, charts, forms, games
and dashboards, read [React resource UI](references/react-resource-ui.md).
Use React inside `ResourceWorker` for every screen. Declare a single `ui` object
in the resource’s `index.json`. Its `script` and optional `styles` paths are relative
to the resource directory. All routes share this Worker. Component trees,
`$file` wrappers and declarative UI actions are rejected. Keep layout, state,
events and data access in the resource.

If the project has `$create-react-resource-ui`,
use it for repository-specific build and verification steps.

Select pages in the root UI with `window.resourcePath`. Use relative links. Keep `location`
and `history` writes within the application mount.

Check feasibility first. Tell the author immediately and at handoff when
isolation limits a requested feature. Explain the affected behavior, evidence,
supported alternatives, trade-offs and missing runtime capability. Obtain
agreement before changing behavior. Continue unaffected work. Never weaken
isolation or change runtime code as an implicit part of resource authoring.

## Operating an existing instance

For local operator work, identify the instance with
`datapath instances list --json` and confirm its binding, health and application
endpoint with `datapath status --instance NAME --json`. Honor the user's selection.
If several targets fit, ask which to use. Treat sandbox errors and degraded
status as inconclusive. Investigate before changing lifecycle state. Keep
management credentials out of source, logs, chat and published files.

Validate an application with `datapath validate --resource PATH --resource-store STORE --json`.
Use `datapath resources resolve --catalog DIR --root ID --json` to check a local
catalog offline. Follow applicable
workspace instructions when working in a checkout.
