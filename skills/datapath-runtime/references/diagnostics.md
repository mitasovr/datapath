# Runtime diagnostics

Read this reference when validation or a local runtime operation fails.

Use this order so source errors are separated from runtime errors:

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

After a fix, rerun validation, restart only when needed, and verify the actual
GraphQL operation or UI state requested by the user.
