# Project and resource lifecycle

Status: single-project instance binding, project watching, candidate validation,
promotion, and rollback are implemented.

## Ownership model

A Datapath runtime instance uses exactly one project at a time. The project file
is the root of runtime configuration and the only registry of resources:

```json
{
  "version": 1,
  "id": "analytics",
  "defaultResource": "home",
  "resources": [
    {"path": "resources/home", "prefix": "home"},
    {"path": "/other/repository/reports", "prefix": "reports"}
  ]
}
```

Paths may be relative to `.datapath` or absolute. This permits resources from
different repositories without composing multiple projects in one runtime.
The project owns prefixes and default selection. Resource files do not know the
project path, prefix, default status, or other resources.

Durable data is resolved per resource. `project.data.path` supplies a default
root, while `resources[].data.path` overrides one resource. Without either, the
runtime uses its system project-data directory. Runtime instance names affect
execution state and ports, not the selected resource database.

## CLI lifecycle

`datapath resources` is an atomic editor for `project.json`:

```sh
datapath resources list --project /path/to/project/.datapath
datapath resources add /path/to/resource --prefix reports --project /path/to/project/.datapath
datapath resources prefix reports analytics --project /path/to/project/.datapath
datapath resources default reports --project /path/to/project/.datapath
datapath resources remove reports --project /path/to/project/.datapath
```

Each edit validates a candidate manifest before replacement. `start`, `restart`,
and `dev` accept `--project`; the instance persists the canonical path in
`project-binding.json`. Rebinding an existing instance to another project is
rejected rather than silently replacing its identity.

The old `datapath source` commands and `sources.json` registry are not part of
the current contract. Migrate each instance by moving its resource paths into a
single project manifest, assigning prefixes and a default resource, binding the
instance to that project, and archiving the legacy registry only after runtime
acceptance succeeds.

## Compiled routing contract

The compiler produces one resource catalog for both development and packaged
runtimes. Each entry contains `id`, `label`, `prefix`, and `isDefault`; resource
declarations never receive filesystem paths or prefixes through UI context.

`/` is not part of any resource's route space. It redirects to the default
resource prefix. Every resource, including the default, is mounted below its
project prefix, so a resource's internal route cannot shadow another resource.
Legacy `?resource=<id>` links are canonicalized to the corresponding prefixed
URL.

Every rendered resource receives a safe `resources` context with `id`, `label`,
`isDefault`, and `isCurrent`. A `navigate` action may set `to.resource` to a
resource ID and optionally set a route, params, search, or hash. The runtime
resolves the project-owned prefix; declarations do not construct raw
cross-resource URLs.

## Instance discovery and ports

`datapath instances list [--json]` reports known names, state, port, project
binding, and Compose status. If exactly one instance is running, instance-scoped
commands select it automatically. If multiple instances run, `--instance` is
required. New instances choose an available host port, and explicit collisions
with ports reserved by another instance are rejected.

For project work and verification, reuse a healthy running instance bound to
the target project by default. Check the project binding and endpoint with
`datapath instances list --json` and `datapath status --instance <name> --json`.
For this repository, keep only `local` running with the consolidated project
in `examples/ui-vega`. Its source watcher is disabled. Restart that same
instance when needed to apply changes.
An explicit selection takes precedence. If multiple suitable instances remain
and the task context does not identify one, ask the user to choose. If none is
suitable, report that before starting anything. Starting an additional instance,
including an isolated acceptance-test instance, requires explicit user
authorization. This also applies to a watcher candidate.

## Watch and promotion

When enabled, the watcher fingerprints `project.json` and every referenced resource root. A
valid change is compiled and tested in an isolated candidate runtime before a
rolling promotion. Invalid or unhealthy candidates preserve the active runtime.
Promotion is a validated restart, not a zero-downtime network switch.

## Remote deployment

Remote deployment will use an immutable project bundle containing the project
manifest, referenced resource declarations, revision, and checksums. A remote
runtime will never depend on a local path from the CI worker that submitted it.
