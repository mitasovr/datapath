# Resource management API

DP-6788C replaces the original DP-5BAAE project deployment proposal.
A local operator can replace the entire root of an existing instance.
The running instance supplies its work directory, versioned resource store,
port and base path. The listener exposes one current revision. There is no
package history, project editor or independent installation of peers.

## Local release API

Use a fresh operator token of at least 32 ASCII characters. Keep it private.
The listener is separate from the gateway and binds to loopback. It inherits
the instance mount. This example assumes a gateway mounted at `/`.

```sh
export DATAPATH_MANAGEMENT_TOKEN="$(openssl rand -hex 32)"
datapath manage --port 3282 serve --instance local
```

From another shell with the same token, inspect the current root and validate
the proposed package before deploying. For a nested gateway, put
`--base-path /tasks` after `manage` on client calls. The listener discovers
the mount from the selected instance.

```sh
datapath manage list
datapath manage info CURRENT_ID
datapath manage validate /path/to/resource
datapath manage deploy /path/to/resource --if-match CURRENT_REVISION
datapath manage operation OPERATION_ID
```

Replacing a backend or introducing one anywhere in the dependency graph
requires `serve --trusted-backend`. dbt models and macros are executable.
Use this mode only for reviewed sources, including the contents of the store.
The API never gives a Worker extra GraphQL access.

## Operations

All paths below are relative to the runtime mount on the management port.
Every request needs `Authorization: Bearer TOKEN`.

| Method and path | Result |
| --- | --- |
| GET `/api/resources` | One current root with ID, URL and revision |
| GET `/api/resources/{id}` | Current metadata and quoted ETag |
| POST `/api/resources/{id}/validate` | Validate a ZIP and the resolved graph without activation |
| PUT `/api/resources/{id}` | Replace the application with the uploaded root and its dependencies |
| DELETE `/api/resources/{id}/data` | Permanently remove registered inactive runtime data in this work directory |
| GET `/api/operations/{id}` | Queued, succeeded or failed operation |

PUT and DELETE require the ETag of the **current root** in `If-Match` even
when the target ID differs. Missing conditions return 428, stale revisions
return 412. There is no create or root-delete operation. Mutations return
202 with a polling Location. Supply `Idempotency-Key` for retries. Reusing
a key for a different request returns 409. CLI mutations wait by default
unless called with `--no-wait`.

## Delivery and identity

Use `Content-Type: application/zip` with `index.json` at the archive root.
CLI packaging reads regular files recursively without filtering by extension
or requiring a declaration for each file. This includes JSX, compiled assets,
binary files, SQL models, macros, schemas and PDF extraction definitions.
Keep secrets and user data outside the resource directory. Agent instructions
and Finder metadata are omitted. Links, ambiguous paths, private settings and
runtime directories are invalid. The current bounds are 256 files, 800,000
bytes per file and 2,500,000 bytes for both the ZIP and its expanded contents.
Oversized packages fail as a whole.

The server checks manifest identity, exact dependency pins, source files,
storage compatibility and compilation before stopping services. Dependencies
come from the [versioned store](resource-graph.md#launch-an-application).
The server stages the uploaded root privately. It never writes to the
operator's original resource folder. A new ID gets new storage. Returning
to a known ID reopens retained data. Revision changes include reactivation
of the same source. Restart the listener after switching the instance
directory or gateway endpoint.

## Recovery and deletion

Activation holds the installation lock and snapshots affected databases,
the prior binding and build. A failed startup or gateway probe attempts
restoration. An incomplete recovery returns 503 and blocks further writes.
Stop changes and inspect `management-recovery` inside the instance state.
Keep those snapshots private. Do not remove recovery evidence to force startup.

To discard an inactive installation, review its ID and current root revision
first. `datapath manage delete-data INACTIVE_ID --if-match CURRENT_REVISION`
removes that ID's retained data, including dependency data, event checkpoints
and connector settings. This is irreversible. It leaves source packages and
the active application alone. The server refuses to delete an active root,
unknown storage or a nested installation.
