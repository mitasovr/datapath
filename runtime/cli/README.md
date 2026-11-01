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
datapath dev --project /path/to/project/.datapath
```

`dev` validates the project, starts the shared data runtime, selects the only UI resource, and starts Vite. Use `--resource RESOURCE_ID` when a project contains multiple resources. Stopping the command also stops the data runtime.

## Runtime instances

```sh
datapath start --instance local --project /path/to/project/.datapath
datapath status --instance local
datapath stop --instance local
```

Instance state is stored outside the source project. On macOS the default is
`~/Library/Application Support/Datapath/instances/<name>`; on Linux it is
`${XDG_DATA_HOME:-~/.local/share}/datapath/instances/<name>`. Set
`DATAPATH_DATA_HOME` to override the root directory.

`start` uses the released Docker images selected by `DATAPATH_VERSION` and
`DATAPATH_IMAGE_NAMESPACE`. `dev` builds the images from the current checkout.
When the CLI runs directly from a Git checkout, `start` and `restart` build and
use the local `dev` images instead of attempting to pull an unpublished release.

## Runtime operations

```sh
datapath restart
datapath logs --instance local
datapath logs gateway --tail 100 --instance local
datapath logs steampipe --follow --instance local
datapath config get port --instance local
datapath config set port 4280 --instance local
```

`restart` validates and compiles every registered source, recreates the runtime,
checks GraphQL, and restarts the source watcher. Without `--instance`, it reuses
the only running Datapath instance. If discovery is unavailable, no instance is
running, or multiple instances are running, it stops before mutation and requires
an explicit `--instance`. `logs` accepts an optional
service and supports bounded output or follow mode. Port configuration is stored
in the protected instance `runtime.env`; changing it requires a start or restart.
`status` prints both the endpoint and source watcher state.

## Project sources

One instance can compose resources from multiple repositories:

```sh
datapath source add /path/to/first-repository --watch --instance local
datapath source add /path/to/second/.datapath --instance local
datapath source list --instance local
datapath source status --instance local
datapath source remove project-id --instance local
datapath start --instance local
```

`source add` accepts either a repository containing `.datapath` or the
`.datapath` directory itself. It validates the project before atomically updating
the instance registry. `source status --json` reports validity, Git revision,
watch mode, and diagnostic counts. When `start` runs, watched sources are
monitored by a background supervisor. A valid change is built and tested in an
isolated candidate runtime before a rolling restart promotes it to the active
instance. Invalid changes preserve the previous runtime and appear in
`source status --json`. If the promoted runtime fails its final health check, the
previous state is restored and restarted.

When sources are registered, `start` compiles all of them into one snapshot and
rejects identity conflicts. With no registered sources, `--project` remains the
single-project fallback. See
[`docs/09-source-lifecycle.md`](../../docs/09-source-lifecycle.md) for the full
lifecycle contract.

## Contracts

Versioned JSON Schemas live in `runtime/contracts/schemas`. They cover Datapath-owned declarations. GraphQL, SQL, Vega-Lite, and the Hasura OpenDD objects inside the subgraph wrapper remain native specifications.
