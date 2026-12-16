---
name: datapath-runtime
description: Create, validate, connect, run, and troubleshoot file-defined Datapath resources. Use when a user asks to set up Datapath or build and operate a Datapath data interface.
---

# Datapath runtime

Use the installed `datapath` CLI as the authority for validation and runtime
lifecycle. Keep edits scoped to the target resource and necessary project
registration and UI build files. Never edit runtime code, shared schemas,
compiler behavior, host widgets, instance state or generated server metadata
to make a resource work.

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

Use a plain `<a href>` for user navigation to another registered resource root. Keep `location` and `history` writes within the current resource prefix.

Check feasibility first. Tell the author immediately and at handoff when
isolation limits a requested feature. Explain the affected behavior, evidence,
supported alternatives, trade-offs and missing runtime capability. Obtain
agreement before changing behavior. Continue unaffected work. Never weaken
isolation or change runtime code as an implicit part of resource authoring.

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
  the current upload context. Do not infer an instance from a filename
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

Use the bound project's resource data types and schemas for upload validation.
Resource models project the stored form data for queries.

1. When working in the Datapath repository itself, follow
   `docs/15-project-task-tracker.md`: select or create the relevant task and
   persist `in_progress` before implementation. A task is not complete until
   its final state and verification source are persisted through the Form API.
2. Resolve the target instance/project as above, then inspect that project's
   manifest and source resources. Preserve conventions and unrelated changes.
3. Check `datapath --version`. Check Docker only when the request requires a
   running local instance.
4. Make the smallest source change, including the React build when needed, that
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
