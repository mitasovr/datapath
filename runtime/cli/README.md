# Datapath CLI

See [Python source registry](../../docs/resource-events.md#python-source-registry) for `datapath connectors install`, `apply` and `list`.

The CLI validates resource projects, manages named local runtime instances, and
installs the bundled `datapath-runtime` Agent Skill for supported assistants.

```sh
datapath agent status
datapath agent install codex
datapath agent install all --scope project --project . --yes
datapath agent uninstall codex
```

See `docs/11-agent-skill.md` in the source repository for adapter paths,
ownership rules, and packaging behavior.

The MVP CLI validates complete projects before invoking the lower-level data and frontend runtimes.

## Initialize

During repository development, replace `datapath` in the examples below with
`python3 runtime/cli/datapath.py`.

```sh
datapath init /path/to/project
```

The command creates `/path/to/project/.datapath` and refuses to overwrite an existing manifest.

## Validate

```sh
datapath validate --project /path/to/project/.datapath
datapath validate --project /path/to/project/.datapath --json
```

Validation covers JSON syntax, manifest structure, safe relative paths, file existence, identifier uniqueness, resource-relative ui.script and ui.styles paths, UTF-8 asset sizes, query references and Hasura subgraphs. Native tools still validate GraphQL execution, Hasura OpenDD semantics, and SQL execution during build or startup.

Diagnostics contain a severity, stable `DP` code, file, message, and optional remediation hint. The command exits with status 1 when errors exist.

## Check a resource graph

```sh
datapath resources resolve --catalog examples/resource-catalog --root shop --json
```

See [local resource graphs](../../docs/resource-graph.md) for package versions,
exact dependencies, namespace diagnostics and the boundary with project validation.

## Develop

```sh
datapath dev --project /path/to/project/.datapath --instance preview
```

`dev` validates and compiles the same project contract used by `start`, starts
the shared data runtime, and serves the compiled resource catalog through Vite.
Stopping the command also stops that instance. Development and packaged
runtimes differ in delivery and image acquisition, not compiler semantics.

## Runtime instances

```sh
datapath start --instance local --project /path/to/project/.datapath
datapath status --instance local
datapath stop --instance local
datapath instances list
```

Instance state is stored outside the source project. On macOS the default is
`~/Library/Application Support/Datapath/instances/<name>`; on Linux it is
`${XDG_DATA_HOME:-~/.local/share}/datapath/instances/<name>`. Set
`DATAPATH_DATA_HOME` to override the root directory.

`start` and `restart` reuse the locally available Docker images selected by
`DATAPATH_VERSION` and `DATAPATH_IMAGE_NAMESPACE`. Docker Compose fetches an
image only when it is missing. Use `--pull-images` to refresh versioned images
explicitly or `--build-images` to rebuild images from the current checkout.
`dev` always rebuilds the local `dev` images before starting the development
frontend.

## Runtime operations

```sh
datapath restart
datapath logs --instance local
datapath logs gateway --tail 100 --instance local
datapath logs sqlite-connector --follow --instance local
datapath config get port --instance local
datapath config set port 4280 --instance local
```

`restart` validates and compiles the instance's bound project, recreates the
runtime, checks GraphQL, and restarts the project watcher. Without `--instance`,
runtime commands reuse the only running Datapath instance. When multiple
instances are running, every runtime command requires an explicit name. With no
running instance, instance-scoped commands require a name; `start` and `dev` may
create the conventional `local` instance when no name is given. `instances list
--json` reports names, states, ports, and project bindings. `logs` accepts an optional
service and supports bounded output or follow mode. Port configuration is stored
in the protected instance `runtime.env`; changing it requires a start or restart.
New instances select an available host port; an explicitly configured port that
conflicts with another instance is rejected.

## Project resources

One runtime instance is bound to one project. The project manifest is the only
resource registry and may reference resource directories inside or outside its
repository:

```sh
datapath resources list --project /path/to/project/.datapath
datapath resources add /other/repository/resource --prefix reports --project /path/to/project/.datapath
datapath resources prefix resource_id analytics --project /path/to/project/.datapath
datapath resources default resource_id --project /path/to/project/.datapath
datapath resources remove resource_id --project /path/to/project/.datapath
```

Every resource has a project-owned URL prefix, while `defaultResource` names
the resource reached from `/`. The resource itself does not know its prefix,
default status, or project. Edits are validated before the manifest is replaced
atomically. See
[`docs/09-source-lifecycle.md`](../../docs/09-source-lifecycle.md) for the full
lifecycle contract.

The optional project `data.path` defines the default durable-data root. A
resource entry may override it with its own `data.path`; relative paths resolve
from the project directory. Without either declaration, the CLI uses the system
project-data directory. Instance state and durable resource data are separate,
so starting the project under another instance name does not create a new
database.

## Contracts

Versioned JSON Schemas live in `runtime/contracts/schemas`. They cover Datapath-owned declarations. GraphQL, SQL, and the Hasura OpenDD objects inside the subgraph wrapper remain native specifications.

## Local release API

For a trusted local operator, `datapath manage` talks to a separate foreground
listener on 127.0.0.1. Use a running, populated instance with automatic source
watching disabled. To stop the watcher and persist that setting on an existing
binding, add `--disable-watch` to `serve`. In one shell, generate a random secret and run the listener
in the background so the client inherits the same environment.

```sh
export DATAPATH_MANAGEMENT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export DATAPATH_MANAGEMENT_PORT=3282
datapath manage serve --instance local &
manager_pid=$!
# Wait for "Management listening" before calling the API.
datapath manage list
datapath manage info main
datapath manage validate ./demo
datapath manage deploy ./demo --create
datapath manage info demo
# Use the revision you started editing from.
datapath manage deploy ./demo --if-match "$base_revision"
# Deletion requires the latest reviewed revision too.
datapath manage delete demo --if-match "$published_revision"
kill -TERM "$manager_pid"
```

The example assumes ./demo/index.json declares id demo. Replace the two revision
variables with values from info. A 412 means the active version changed. Review
and reconcile changes before trying again. All client responses are JSON.
Use `--no-wait` on deploy/delete and `datapath manage operation ID` to poll.
Pass `--idempotency-key KEY` to replay the same request after a lost response.

By default only a self-contained UI release with `manifestVersion: 1`,
an exact SemVer `version`, a lowercase id, `queries: []`,
`ui.script` under ui/ ending in .js, optional ui.styles ending in .css and
optional routing.file pointing to routes.json is supported. CLI packages these
files directly from the directory. Build the UI first. Source files and tests
stay with the author. The ZIP root must contain index.json. Maximum 800,000
bytes per file and 2,500,000 bytes for the ZIP and its expanded contents.
Do not include directory entries, symlinks, extra files or build scripts.
Existing bindings outside resources/{id}, backend declarations and the default
resource on delete are protected. Keep edits in a separate author directory.

HTTP clients use a Bearer token and application/zip for validation and deployment.
See the [API plan](../../docs/25-resource-management-api.md) for routes and
preconditions. Git/URL import and public hosting remain outside this local API. Stop the listener before
offline project edits or instance lifecycle operations. In-process errors roll
back file changes. After an abrupt process or disk failure verify the project
and active revision before resuming.

### Trusted SQLite resources

Use the following mode only with packages reviewed by the local operator. It
runs dbt on the host with operator privileges. The token grants deployment
authority. Do not expose this listener or give it to untrusted authors.

```sh
# Use the token and port above, with the previous listener stopped.
datapath manage serve --instance local --trusted-backend
```

From another shell with the same token, target an existing **populated** project
that does not already have Task Tracker. The bundled example already links it,
so the create precondition will correctly fail there.

```sh
datapath manage validate examples/basic/.datapath/resources/tasktracker
datapath manage deploy examples/basic/.datapath/resources/tasktracker --create
```

The client includes the declared UI, routes, GraphQL documents, Hasura
subgraph, data type schemas, dbt project and package manifests and SQL/YAML
models. Keep build tools and UI sources in the author checkout. Existing project
bindings and worker grants remain operator-owned. Resources linked outside the
managed directory remain read-only.

Validation compiles the proposed whole project without starting services.
Deployment checks the active instance, stops it, snapshots SQLite databases,
switches the compiled files and starts the same instance. This temporarily
interrupts all applications. Startup runs dbt, prepares connectors and Hasura,
registers forms, runs GraphQL smoke queries and resumes resource events.
A failed activation restores the prior release and local database snapshots.
A failed recovery leaves management-recovery in the instance state and blocks
writes pending operator review. External effects and hard process crashes are
outside this rollback guarantee. Deletion keeps the database. A new installation
cannot silently attach retained data or migrate an existing database path.
