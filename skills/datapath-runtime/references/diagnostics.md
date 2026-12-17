# Runtime diagnostics

Read this reference when validation or a local runtime operation fails.

For a standalone resource, follow [management diagnostics](publishing.md#errors).
The commands below are for an operator with access to the project.

```sh
datapath --version
datapath validate --project <path> --json
datapath resources list --project <path> --json
datapath instances list --json
datapath status --instance <name>
datapath logs --instance <name> --tail 200
```

Narrow logs to `steampipe`, `connector`, `engine`, or `gateway` when the failing
boundary is known. Preserve the last-known-good runtime while investigating a
failed watcher candidate. Do not delete compiled state, volumes, or instance
directories as a first response.

Interpret boundaries as follows:

- validation diagnostics: fix source declarations;
- Steampipe failure: check plugin version, connection config, source API, and SQL;
- connector failure: check SQL surface and connector introspection;
- engine failure: check composed Hasura metadata and GraphQL name conflicts;
- gateway failure: check compiled frontend resource loading and routing;
- watcher failure: inspect the durable watcher diagnostic and retain the active
  snapshot until a new candidate passes.

For UI-only edits, expect watcher `status: ready` and `mode: frontend-only`.
The browser polls `/runtime/revision.json` every second and applies the complete
immutable generation without document reload, preserving URL search state. Check
the commit pointer and its referenced snapshot when an open page appears stale.
GraphQL document, backend, or root-redirect changes still use full promotion.
Do not restart containers merely to apply a UI declaration. After changing the
frontend application code itself, deploy the updated frontend bundle and load it
once before expecting the new auto-refresh behavior.

After a fix, rerun validation, restart only when needed, and verify the actual
GraphQL operation or UI state requested by the user.
