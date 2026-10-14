# Datapath CLI

The MVP CLI validates complete projects before invoking the lower-level data and frontend runtimes.

## Initialize

```sh
python3 runtime/cli/datapath.py init /path/to/project
```

The command creates `/path/to/project/.datapath` and refuses to overwrite an existing manifest.

## Validate

```sh
python3 runtime/cli/datapath.py validate --project /path/to/project/.datapath
python3 runtime/cli/datapath.py validate --project /path/to/project/.datapath --json
```

Validation covers JSON syntax, manifest structure, safe relative paths, file existence, identifier uniqueness, entrypoint resolution, UI tree references, query references, visualization bindings, environment references, and the custom Steampipe and Hasura wrappers. Native tools still validate GraphQL execution, Hasura OpenDD semantics, SQL execution, and Vega-Lite rendering during build or startup.

Diagnostics contain a severity, stable `DP` code, file, message, and optional remediation hint. The command exits with status 1 when errors exist.

## Develop

```sh
python3 runtime/cli/datapath.py dev --project /path/to/project/.datapath
```

`dev` validates the project, starts the shared data runtime, selects the only UI resource, and starts Vite. Use `--resource RESOURCE_ID` when a project contains multiple resources. Stopping the command also stops the data runtime.

## Contracts

Versioned JSON Schemas live in `runtime/contracts/schemas`. They cover Datapath-owned declarations. GraphQL, SQL, Vega-Lite, and the Hasura OpenDD objects inside the subgraph wrapper remain native specifications.
