# Datapath CLI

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

Validation covers JSON syntax, manifest structure, safe relative paths, file existence, identifier uniqueness, entrypoint resolution, UI tree references, query references, visualization bindings, environment references, and the custom Steampipe and Hasura wrappers. Native tools still validate GraphQL execution, Hasura OpenDD semantics, SQL execution, and Vega-Lite rendering during build or startup.

Diagnostics contain a severity, stable `DP` code, file, message, and optional remediation hint. The command exits with status 1 when errors exist.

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
datapath logs steampipe --follow --instance local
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

Versioned JSON Schemas live in `runtime/contracts/schemas`. They cover Datapath-owned declarations. GraphQL, SQL, Vega-Lite, and the Hasura OpenDD objects inside the subgraph wrapper remain native specifications.
