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

1. When working in the Datapath repository itself, follow
   `docs/15-project-task-tracker.md`: select or create the relevant task and
   persist `in_progress` before implementation. A task is not complete until
   its final state and verification source are persisted through the Form API.
2. Inspect the repository and find `.datapath/project.json` before creating
   anything. Preserve existing project conventions and unrelated changes.
3. Check `datapath --version`. Check Docker only when the request requires a
   running local instance.
4. Make the smallest declaration change inside the target resource that
   satisfies the request. Project-manifest changes are allowed only when needed
   to register a resource, assign its prefix, or select the default resource.
5. Run `datapath validate --project <path> --json` and resolve every error.
6. When a running result is requested, start or restart the named instance with
   `--project <path>`. One instance binds one project; use `datapath resources`
   to edit that project's resource list.
7. Verify `datapath status`, the reported endpoint, and the requested GraphQL or
   UI behavior. Do not treat container startup alone as success.
8. Report changed source files, validation results, instance name, endpoint, and
   any remaining limitation.

Ask before installing software, changing an unrelated agent configuration,
publishing, deploying remotely, or replacing an existing unmanaged file.
Never write secrets into committed resource declarations; use supported
environment references or runtime configuration.
