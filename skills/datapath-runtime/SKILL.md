---
name: datapath-runtime
description: Create, validate, connect, run, and troubleshoot file-defined Datapath resources. Use when a user asks to set up Datapath or build and operate a Datapath data interface.
---

# Datapath runtime

Use the installed `datapath` CLI as the authority for validation and runtime
lifecycle. The agent's authoring task is to create or change declarations inside
the target resource. Do not change Datapath runtime code, shared schemas,
connectors, compiler behavior, UI component implementations, or files outside
that resource to make a declaration work. Never edit instance state, compiled
outputs, connector metadata, or generated Hasura metadata directly. If the
installed declaration vocabulary cannot express the request, report the missing
capability and ask for a separate runtime change instead of silently expanding
the implementation scope.

## Route the request

- For project or resource creation, read
  [references/resource-authoring.md](references/resource-authoring.md).
- For validation, startup, watcher, GraphQL, or container failures, read
  [references/diagnostics.md](references/diagnostics.md).
- For a simple lifecycle request, use the CLI directly without loading either
  reference.

## Shared workflow

### Resolve the target instance and project

For work against an existing runtime, the target project is the project bound
to the selected running instance, not the working directory or Codex workspace.
Use `datapath instances list --json` to discover instances and their `project`
paths, then `datapath status --instance <name> --json` to verify the selected
instance and obtain its endpoint. Keep the instance name, project path, and
endpoint together throughout authoring, validation, API calls, and replay.

- Honor an instance explicitly selected by the user or unambiguously bound to
  the current upload/queue context. Do not infer an instance from a bare job ID
  or an assumed default port. An established selection persists for that task.
- With one running instance and no explicit selection, use its bound project
  and tell the user which instance is targeted.
- With multiple running instances and no established selection, ask which
  instance to change before authoring declarations or submitting data. Show
  instance names, project paths, and verified endpoints. Even instances bound
  to the same project have distinct runtime/data contexts.
- With no running instance, do not substitute a nearby project or start one
  implicitly for source onboarding. Ask which project/instance to use. Explicit
  project creation and offline declaration work may use the user-specified path.
- Unknown/degraded status, unavailable Docker, or a sandbox connection failure
  is inconclusive. Investigate through the CLI; do not silently switch targets
  or start/stop/restart an instance to resolve selection.

Search compiled format and stable-contract registries only for resources
registered in that bound project's manifest, including explicitly linked
external resource paths. Do not scan unrelated projects or other instances for
contracts or assume that every resource table is a public stable contract.

Shareable page state (sorting, filters, pagination, and selected records) belongs
to declared route query parameters. Change it through `updateSearch` actions;
derive GraphQL variables and controlled UI indicators from the same typed
search context. Read the page-state section in
[resource-authoring.md](references/resource-authoring.md) before adding these
interactions and use composable table components for declarative headers.

1. When working in the Datapath repository itself, follow
   `docs/15-project-task-tracker.md`: select or create the relevant task and
   persist `in_progress` before implementation. A task is not complete until
   its final state and verification source are persisted through the Form API.
2. Resolve the target instance/project as above, then inspect that project's
   manifest and source resources. Preserve conventions and unrelated changes.
3. Check `datapath --version`. Check Docker only when the request requires a
   running local instance.
4. Make the smallest declaration change inside the target resource that
   satisfies the request. Project-manifest changes are allowed only when needed
   to register a resource, assign its prefix, or select the default resource.
5. Run `datapath validate --project <path> --json` and resolve every error.
6. Apply changes to the selected instance through supported CLI/watcher paths.
   Check status before any authorized lifecycle operation; a reachable endpoint
   or unknown/degraded state requires investigation, not a blind restart.
   One instance binds one project; use `datapath resources` to edit its resources.
7. Verify `datapath status`, the reported endpoint, and the requested GraphQL or
   UI behavior. Do not treat container startup alone as success.
8. Report changed source files, validation results, instance name, endpoint, and
   any remaining limitation.

Ask before installing software, changing an unrelated agent configuration,
publishing, deploying remotely, or replacing an existing unmanaged file.
Never write secrets into committed resource declarations; use supported
environment references or runtime configuration.
