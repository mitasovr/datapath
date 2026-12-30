# Datapath CLI

See [Python source registry](../../docs/resource-events.md#python-source-registry) for `datapath connectors install`, `apply` and `list`.

The CLI validates resource applications, manages named local runtime instances, and
installs the bundled `datapath-runtime` Agent Skill for supported assistants.

```sh
datapath agent status
datapath agent install codex
datapath agent install all --scope project --project . --yes
datapath agent uninstall codex
```

See `docs/11-agent-skill.md` in the source repository for adapter paths,
ownership rules, and packaging behavior.

## Create a standalone resource

```sh
datapath init ./resource
mkdir -p store
datapath validate --resource ./resource --resource-store ./store --json
```

The destination must be a new or empty directory. Omit it to use the current
directory. The CLI writes `index.json` and `ui/` directly there. The default
resource ID is `main`. Choose a stable ID before launching the resource.

## Launch

Run `datapath` for interactive startup. You can provide any answers as flags.
In scripts, supply the resource directory, resource store, working directory and
gateway port explicitly. The root ID and `/` are the optional defaults for the
instance name and base path. Use the same arguments for `restart` or `dev`.

```sh
mkdir -p .datapath-data/resource-store
datapath validate --resource examples/basic/hacker_news \
  --resource-store .datapath-data/resource-store --json
datapath start --resource examples/basic/hacker_news \
  --work-dir .datapath-data/news --resource-store .datapath-data/resource-store \
  --instance news --port 8080 --base-path /hackernews --build-images
```

Open [the mounted application](http://127.0.0.1:8080/hackernews/).
The [lifecycle guide](../../docs/09-source-lifecycle.md) covers switching roots,
database ownership, simultaneous installations, CLI discovery and URLs.
The [graph guide](../../docs/resource-graph.md) covers version directories,
explicit dependencies, validation and diagnostics.

## Runtime operations

```sh
datapath instances list --json
datapath status --instance news --json
datapath logs gateway --instance news --tail 20
datapath stop --instance news
```

The instance list comes exclusively from Docker Compose, including stopped
projects that still have containers. A working directory alone creates no entry.
Check `dockerAvailable` before interpreting an empty JSON list.

`start` and `restart` reuse local images selected by `DATAPATH_VERSION` and
`DATAPATH_IMAGE_NAMESPACE`. Use `--pull-images` to refresh versioned images or
`--build-images` to build a checkout. `dev` rebuilds and serves Vite against the
selected gateway. Stopping development also stops that instance.

## Local release API

See the [management guide](../../docs/25-resource-management-api.md) for whole-root
replacement, validation, conditional requests and inactive data deletion.
To inspect a local catalog without starting an instance, run
`datapath resources resolve --catalog DIR --root ID --json`.
Use `validate --resource` with the versioned store to check the application.
The `--project` option on agent commands selects the skill installation
directory only.
