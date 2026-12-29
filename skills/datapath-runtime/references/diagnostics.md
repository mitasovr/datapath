# Runtime diagnostics

Read this reference when validation or a local runtime operation fails.

For a standalone resource, follow [management diagnostics](publishing.md#errors).
The commands below are for an operator with access to the installation.

```sh
datapath --version
datapath validate --resource PATH --resource-store STORE --json
datapath instances list --json
datapath status --instance <name>
datapath logs --instance <name> --tail 200
```

Narrow logs to `form-api`, `sqlite-connector`, `engine`, or `gateway` when the failing
boundary is known. Preserve the last-known-good runtime while investigating a
failed activation. Keep recovery snapshots and inspect diagnostics before
further changes. Check the selected resource, work directory and base URL.

Run `datapath` interactively or supply the missing answers with flags.
For an authorized restart use the original launch settings.

```sh
datapath restart --instance NAME --resource PATH --resource-store STORE \
  --work-dir DIR --port PORT --base-path MOUNT
```

Check the actual GraphQL operation or UI state requested by the user.
Resolve endpoint paths relative to the mount. The frontend revision lives
under `runtime/revision.json`. Reload after changing a packaged application.
