# Resource lifecycle

Each instance serves one root application. Every start resolves its recursive
exact-version dependencies from the [resource store](resource-graph.md#launch-an-application).
An unrelated directory has no effect on the application. The CLI reads the selected
root's `index.json` and the manifests of its dependencies. Use a separate
working directory for installation data.

## CLI lifecycle

Run `datapath` in a terminal to start interactively. Flags supply answers.
The CLI asks for missing values in this order.

| Option | Meaning |
| --- | --- |
| `--resource` | Directory with the root package's `index.json` |
| `--resource-store` | Existing directory of versioned packages, required even if empty |
| `--work-dir` | Dedicated writable directory for this instance |
| `--port` | Explicit gateway port from 1 through 65535 |
| `--instance` | Optional name, defaults to the root resource ID |
| `--base-path` | Optional mount, defaults to `/` |

The first four inputs are required on every launch. In a terminal press Enter
to accept an optional default. For unattended operation pass all six flags or
use noninteractive stdin. With no terminal the CLI reports missing required
inputs before dispatch. The same contract applies to `start`, `restart` and
`dev`. Use a stable explicit name when switching roots in the same directory.
For simultaneous applications use separate names, work directories and ports.

From the repository root, the two established local installations use these
commands. Check status before changing a running installation.

```sh
resources=examples/basic
store=.datapath-data/resource-store
datapath start --instance local --resource "$resources/codex" \
  --resource-store "$store" --work-dir .datapath-data/codex --port 3281 --base-path /
datapath start --instance tracker --resource "$resources/tasktracker" \
  --resource-store "$store" --work-dir .datapath-data/main --port 3283 --base-path /tasks
```

Use `restart` with the same arguments after editing sources. To switch the
application, change `--resource`. Root selection never starts a candidate or
a source watcher. On a new machine prepare any required connectors first.
For a Python wheel use `datapath connectors install NAME --work-dir DIR
--resource-id ID --wheel FILE`. For an existing installation use
`datapath connectors list --instance local`. See [resource events](resource-events.md).

## Ownership model

A fresh installation stores data by root ID within its work directory.
When the directory already holds a single SQLite file with the exact declared
filename, the first launch registers that file in place. Keep the directory
dedicated to that database. A different root receives separate storage even
when it declares the same filename. Switching back reopens the existing data.
Changing the storage driver or filename of a registered root requires an
explicit migration.

The work directory holds the compiled configuration and service settings in
`.runtime/<instance>`. It holds private state, connector installations, event
checkpoints and managed DuckDB under `.runtime-data/<root>`. Dependency data
belongs to the root installation. SQLite mounts for a pre-existing file hide
both internal directories while keeping the file and SQLite journals together.
Only the [management data deletion operation](25-resource-management-api.md)
discards registered inactive data. It requires the current revision.

## Compiled routing contract

The root opens directly at the mount. A root without UI shows a placeholder.
The root UI reads [`window.resourcePath`](24-resource-ui.md#resource-location)
and selects its own pages. Dependency IDs reserve no paths. The root
can expose contributions through [slots](resource-slots.md). A dependency
has no separate page or page-level setup screen in this application.
Application membership supplies no extra Worker query grants. SQLite attachment access
requires an explicit attachment to a direct SQLite dependency.

For a nested mount such as `/org/news`, send the full path to the gateway.
The canonical page is `/org/news/`. GraphQL, forms, health, assets and runtime
snapshots use `/org/news/graphql`, `/org/news/api/forms`, `/org/news/health`,
`/org/news/assets/` and `/org/news/runtime/`. The unprefixed endpoints are
unavailable. The same application can use the root of a domain or subdomain.
Use slash-separated letters, digits, underscores and hyphens for mount segments.

## Instance discovery and ports

```sh
datapath instances list --json
datapath status --instance local --json
datapath status --instance tracker --json
datapath logs gateway --instance local --tail 20
```

The CLI lists only `datapath-*` projects returned by
`docker compose ls --all --format json`. This includes stopped containers.
Removing the containers removes the entry, even if the working directory
still exists. If Docker is unavailable, the JSON result has
`dockerAvailable: false` and an empty list. This does not establish that
the instances have stopped.

Compose records the path to `<work-dir>/.runtime/<instance>/storage.compose.json`.
If a retired service still lists an earlier path, the gateway identifies
the current configuration. The CLI reads resource and port details there.
If the configuration is missing, the entry has a diagnostic and no port.
The CLI never scans home directories or falls back to a saved project binding.

Stop an instance with `datapath stop --instance NAME`. Its data stays in place.
The next launch still requires all four inputs. To change port, supply the
new value when restarting. Investigate degraded or unknown status first.
