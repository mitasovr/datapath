# Development status

Status: pre-release development, version `0.1.0` is not published.

Last reviewed: 2026-10-14.

## Current working system

The repository contains one working end-to-end example:

```text
Hacker News API
  → Steampipe plugin
  → SQL views
  → Hasura PostgreSQL NDC
  → Hasura v3 GraphQL Engine
  → GraphQL operations
  → json-render UI
  → Vega-Lite chart and data table
```

The example has a two-column interface, a navigation tree, a chart of stories by
day, and a table of recent stories. Loading, error, and empty states are handled.
GraphQL root fields use the `resource__scope__table` namespace.

## Implemented

### Resource contracts and compilation

- `.datapath/project.json` and indexed resource directories;
- version 1 JSON Schemas for project, resource, UI, visualization, Steampipe,
  and Hasura wrapper declarations;
- semantic validation across files with stable `DP` diagnostic codes;
- compilation of multiple resources into shared Steampipe and Hasura inputs;
- compilation of every UI resource into runtime JSON loaded by the generic
  frontend at runtime rather than embedded during the image build;
- native GraphQL, SQL, Vega-Lite, and Hasura OpenDD content where a platform DSL
  is unnecessary.

### Runtime

- Steampipe with resource-declared pinned plugins and connections;
- SQL bootstrap and view creation;
- Hasura PostgreSQL NDC introspection;
- Hasura v3 metadata generation and a shared GraphQL endpoint;
- React, json-render, Vega-Lite, and GraphQL-backed table rendering;
- production frontend and GraphQL gateway in one nginx-based image;
- Docker Compose lifecycle and health checks;
- instance state stored outside project repositories by the public CLI.

### CLI

- `datapath init`;
- `datapath validate`, including JSON diagnostics;
- `datapath dev` for the source-checkout development workflow;
- `datapath start`, `datapath stop`, and `datapath status` for named local
  instances;
- `datapath restart`, service-scoped `datapath logs`, and persistent instance
  port configuration;
- version reporting and external instance directories on macOS and Linux.

### Distribution preparation

- multi-platform Dockerfiles for `linux/amd64` and `linux/arm64`;
- parameterized Docker Hub image names and versions;
- GitHub CI for validation, tests, frontend builds, compilation, and Compose;
- a tag-driven release workflow for Docker Hub, GitHub Releases, SBOM,
  provenance, and Homebrew tap updates;
- a generated Homebrew formula that supplies the Docker Hub namespace and
  runtime version to the installed CLI;
- Python runtime and frontend unit-test coverage gates with machine-readable,
  HTML, and combined Markdown reports;
- a clean, isolated Docker acceptance environment covering GraphQL, watched
  source promotion, restart, and cleanup;
- an installed release-archive acceptance environment using an empty prefix and
  release-versioned Docker image names;
- successful local image builds and an end-to-end production-runtime test.

## Not implemented yet

### Source registration and live updates

The persistent multi-repository registry and its CLI are implemented:

```sh
datapath source add /path/to/repository --watch
datapath source list
datapath source status
datapath source remove project-id
```

A local instance compiles resources from all registered projects, rejects
cross-project identity collisions, and retains its last-known-good runtime when
an update fails. Resource fingerprints and cached compilation units let watcher
updates rebuild only changed resources before the complete shared output and
Hasura composition are validated. A background watcher observes opted-in
sources, debounces changes, starts an isolated candidate runtime, checks
GraphQL, and performs a rolling promotion with rollback. Zero-downtime network
switching is not implemented. The lifecycle is specified in
[09-source-lifecycle.md](./09-source-lifecycle.md).

### Remote deployment

There is no resource bundle command, remote instance API, authentication model,
or CI deployment command yet. A future `datapath deploy` should send an immutable
resource bundle and source revision to an existing instance without copying
files directly into container volumes.

### Data and UI capabilities

- direct user-owned PostgreSQL example;
- KPI or metric component;
- interactive filters and reactive GraphQL variables;
- multiple pages and navigation actions;
- multiple databases and cross-source relationships;
- Airbyte declarations and execution;
- authenticated and custom Steampipe plugins;
- proxy or extraction adapters;
- permissions and production authentication;
- stronger native GraphQL, Vega-Lite, SQL, and OpenDD validation;
- pagination, caching, query limits, and observability.

### Agent experience

- first cross-assistant setup, resource-authoring, and diagnostics skill;
- safe CLI-managed skill installation for Codex, Claude Code, and Cursor;
- source exploration and visualization skills;
- troubleshooting and repair workflows;
- agent-driven clean-install acceptance test.

## Work required before the first public release

1. Complete legal review of the adopted ELv2 model, third-party notices,
   Steampipe aggregation, and the user-project clarification.
2. Designate the legal copyright holder and commercial licensing contact.
3. Create the public GitHub repository and configure its Git remote.
4. Create the two Docker Hub repositories.
5. Create the `homebrew-tap` repository.
6. Configure the GitHub Actions variables and secrets documented in
   [06-distribution.md](./06-distribution.md).
7. Run CI on GitHub, publish a release candidate, and test Homebrew installation
   on a clean Apple Silicon and Intel environment.
8. Test Linux installation and both published image architectures.
9. Document upgrade, rollback, logs, diagnostics, and recovery procedures.

## Recommended next engineering sequence

The initial three-part runtime lifecycle plan is complete. The next sequence
should split richer source exploration and visualization guidance into focused
skills, then add immutable remote bundles and authenticated deployment.

Testing commands, coverage scopes, thresholds, and report formats are documented
in [10-testing.md](./10-testing.md).
Agent skill packaging and installation are documented in
[11-agent-skill.md](./11-agent-skill.md).

