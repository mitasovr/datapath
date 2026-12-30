# Datapath

Datapath is a local runtime for data apps defined in files. A resource can declare how data enters the app, how it is stored and transformed, which models are exposed over GraphQL, and how the web UI presents them. Datapath validates the declarations and runs the services with Docker Compose.

Build resource interfaces with [React in ResourceWorker](docs/24-resource-ui.md).
Use [$create-react-resource-ui](.agents/skills/create-react-resource-ui/SKILL.md)
for new screens and interactions. Interface files point directly to the script and optional stylesheet.

For a new application, start with a directory containing `index.json`.
The [shop example](docs/resource-slots.md#run-the-shop) shows a root package
and two versioned dependencies.

The independent examples include [Hacker News](examples/basic/README.md), a file uploader, a project tracker, and a browser for published tables.

## Quick Start

Use a checkout, Python 3.12 and a running Docker Engine with Docker Compose v2.

```sh
python3.12 -m venv .venv.local
. .venv.local/bin/activate
python3 -m pip install dbt-core==1.11.17 dbt-sqlite==1.10.0
mkdir -p .datapath-data/resource-store
python3 runtime/cli/datapath.py start --instance news --port 8080 --base-path / \
  --resource examples/basic/hacker_news \
  --resource-store .datapath-data/resource-store --work-dir .datapath-data/news --build-images
```

Open [Hacker News](http://127.0.0.1:8080/) and review the connection request.
Run `python3 runtime/cli/datapath.py` for interactive startup. Each instance
serves one root and its explicitly declared dependencies. Supply a separate
port and working directory for another instance. The [launch guide](docs/09-source-lifecycle.md)
covers the local Codex and tracker installations and nested URL mounts.

```sh
python3 runtime/cli/datapath.py status --instance news --json
python3 runtime/cli/datapath.py stop --instance news
```

## Learn more

- [System overview](docs/01-system-overview.md)
- [Resource model](docs/05-resource-model.md)
- [Resource management API](docs/25-resource-management-api.md)
- [Build a web UI for a resource](docs/24-resource-ui.md)
- [Testing](docs/10-testing.md)

## License

Datapath is available under the [Elastic License 2.0](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for bundled dependencies.
