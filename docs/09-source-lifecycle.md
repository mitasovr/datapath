# Source lifecycle

Status: registry, multi-project snapshot compilation, automatic watching,
candidate validation, promotion, and rollback are implemented.

## Purpose

A Datapath runtime instance is independent from any one source repository. One
instance can register projects from multiple working directories, while each
repository keeps its `.datapath` declarations under version control.

```sh
datapath source add /path/to/repository --watch --instance local
datapath source list --instance local
datapath source status --instance local
datapath source remove project-id --instance local
```

The source identity is the project `id` from `.datapath/project.json`. The same
project path may be re-added to change its watch setting. A different path with
the same project id is rejected.

## Instance state

The registry and derived state live outside source repositories:

```text
instances/<instance>/
  sources.json
  runtime.env
  compiled/
  connector/
  engine/
```

`sources.json` contains absolute paths because it describes one local machine.
It is runtime state and must not be committed to a project repository.

## Snapshot build

`datapath start` uses every registered source. If an instance has no registry
entries, the explicit `--project` argument or current project remains a
backward-compatible fallback.

The compiler fingerprints each resource directory and stores its compiled unit
inside the successful snapshot. A subsequent build reuses unchanged units and
rebuilds only resources whose declarations or referenced files changed. It then
reassembles the complete Steampipe, frontend, SQL, and Hasura inputs and validates
the shared composition; caching never bypasses cross-resource checks.

Project ids, resource ids, Steampipe connections, Hasura subgraphs, and composed
GraphQL names must be collision-free across the complete source set. The
compiled directory is replaced only after candidate compilation succeeds, so a
compiler error retains the last valid snapshot. Candidate runtimes are seeded
with the active snapshot cache, allowing watched updates to use the same
incremental path.

Hasura subgraphs remain independently declared by resources. The runtime-level
build performs the final shared metadata and GraphQL composition checks.

## Watch mode

`datapath start` launches one background watcher when an instance has at least
one source with `watch` enabled. `datapath stop` terminates it, while
`datapath status` reports whether it is running.

The watcher:

1. observes declaration files below each watched `.datapath` directory;
2. debounces related filesystem events;
3. captures one consistent source snapshot;
4. validates every changed project and all cross-source identities;
5. starts an isolated candidate runtime on an ephemeral localhost port;
6. verifies Steampipe, PostgreSQL NDC, Hasura Engine, the gateway, and a GraphQL
   smoke query;
7. stops the candidate and active containers only after candidate validation;
8. promotes the compiled, connector, and engine state and recreates the active
   runtime;
9. restores and restarts the previous state if the promoted active runtime fails;
10. publishes durable diagnostics for both successful and failed attempts.

Promotion is a validated rolling restart, not a zero-downtime network switch.
The active instance remains available while the candidate is tested, followed by
a short restart window during promotion.

The watcher does not follow arbitrary files outside registered project roots. A
deleted, moved, temporarily incomplete, or runtime-invalid change produces a
diagnostic without replacing the last-known-good active runtime.

## Remote deployment

Local source registration is path-based. Remote deployment will use immutable
bundles containing source identity, revision, declarations, and checksums. A
remote runtime will never depend on a path from the CI worker that submitted the
bundle.
