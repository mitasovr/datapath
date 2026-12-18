# Datapath

Datapath is a local runtime for data apps defined in files. A resource can declare how data enters the app, how it is stored and transformed, which models are exposed over GraphQL, and how the web UI presents them. Datapath validates the declarations and runs the services with Docker Compose.

Build resource interfaces with [React in ResourceWorker](docs/24-resource-ui.md).
Use [$create-react-resource-ui](.agents/skills/create-react-resource-ui/SKILL.md)
for new screens and interactions. Interface files point directly to the script and optional stylesheet.

The example project includes a manually refreshed [Hacker News dashboard](docs/resource-events.md#manual-airbyte-snapshots), a file uploader, a project tracker, and a browser for published tables.

## Quick Start

From a checkout, with Python 3.12 and a running Docker Engine with Docker Compose v2:

```sh
python3.12 -m venv .venv.local
. .venv.local/bin/activate
python3 -m pip install dbt-core==1.11.17 dbt-sqlite==1.10.0
python3 runtime/cli/datapath.py validate --project examples/ui-vega/.datapath
python3 runtime/cli/datapath.py start --instance local --project examples/ui-vega/.datapath --build-images
```

Open the [resource catalog](http://127.0.0.1:3281/main), [project tracker](http://127.0.0.1:3281/tasktracker) or [Hacker News dashboard](http://127.0.0.1:3281/hacker-news). The first start builds local images and pulls upstream images. Run `python3 runtime/cli/datapath.py status --instance local` for the configured endpoint and service status.

To stop the example:

```sh
python3 runtime/cli/datapath.py stop --instance local
```

## Learn more

- [System overview](docs/01-system-overview.md)
- [Resource model](docs/05-resource-model.md)
- [Resource management API v1 plan](docs/25-resource-management-api.md)
- [Build a web UI for a resource](docs/24-resource-ui.md)
- [Testing](docs/10-testing.md)

## License

Datapath is available under the [Elastic License 2.0](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for bundled dependencies.
