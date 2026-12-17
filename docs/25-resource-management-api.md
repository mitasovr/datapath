# Resource management API v1

Design proposal, DP-5BAAE. The [local CLI](../runtime/cli/README.md#local-release-api) supports UI uploads and opt-in same-instance activation of trusted SQLite resources. Empty instances, crash recovery and remote sources remain planned.

An author builds and tests a resource locally or in CI. One deploy request installs
or replaces it on an already running instance. The caller receives a working URL
or actionable diagnostics without manually restarting anything. Git is optional.
The first release targets a single trusted operator and a local instance.
Automatic service restarts can interrupt other resources during backend changes.
Zero downtime and public multi-tenant operation need separate acceptance tests.

## Existing pieces and gaps

| Evidence | Reuse | Missing |
| --- | --- | --- |
| [ProjectResources](../runtime/cli/project_resources.py) and [CLI](../runtime/cli/datapath.py) | List, show, add, remove, prefix, default and atomic manifest writes | Install files, track active revisions, coordinate API and local writers |
| [Validator](../runtime/cli/validation.py) and [compiler](../runtime/data/scripts/compile_resources.py) | Check the complete project, compose subgraphs and compile frontend assets | Validate an untrusted package before project compilation. Both paths assume a populated project |
| [Gateway](../runtime/frontend/apps/web/nginx.conf) and [Compose](../runtime/data/compose.yaml) | Application URL, GraphQL, forms and compiled frontend | An authenticated management listener that survives gateway recreation |
| [Watcher](../runtime/cli/source_watcher.py) | Publish an immutable frontend revision when backend files and root redirect are unchanged | Invoke explicitly under a shared lock. Avoid double publication by the watcher |
| [Runtime lifecycle](../runtime/data/scripts/manage.py) | Storage deployment, Steampipe, connector introspection, Hasura metadata, forms, smoke checks, resource events and backup helpers | Durable job state and recovery across project files, data and services. Existing promotion starts a second candidate instance |
| [Example bindings](../examples/ui-vega/.datapath/project.json) | Project owns prefix, data location and worker grants | Handle external paths and aliases. The resource dashboard serves /hacker-news and table_browser serves /tables |

## Proposed contract

Use one management endpoint per instance, bound to loopback with an operator
credential for local use. Keep it separate from resource Worker traffic and the
public application URL. Run a small host process alongside Compose, reusing the
Python management modules. Keep its credentials and lifecycle privileges out of
the gateway, uploaded packages and Workers. The CLI calls the same service.
Keep existing offline project editing commands available.

| Operation | HTTP | Result |
| --- | --- | --- |
| list | GET /api/resources | Authorized active resources with id, prefix, URL and revision |
| info | GET /api/resources/{id} | Active metadata and strong ETag. Include a safe source reference and resolved Git commit when available |
| validate | POST /api/resources/{id}/validate | Check a proposed installation against the project without publication |
| deploy | PUT /api/resources/{id} | Create or replace the entire package and activate it |
| delete | DELETE /api/resources/{id} | Unpublish and detach the binding. Retain user data |
| Operation status | GET /api/operations/{id} | Progress or terminal result for a submitted job, scoped to the caller |

The status endpoint supports the five commands. CLI waits by default and prints
the operation ID on timeout. A completed deploy returns id, active revision,
application URL, and artifact digest. A fresh info request supplies the next ETag.
No pull, MCP, server-side authoring, incremental transfers, build execution or
automatic Git polling in v1.

### Delivery and identity

- CLI packages a local directory as a ZIP and uploads binary bytes. No local
  server path parameter. A remote agent needs no shared filesystem. Send only
  release files, never the entire development repository by default.
- Accept the same package as an HTTPS archive or a Git tree in later increments.
  JSON examples follow. Resolve a branch or tag once to a commit and use those
  exact bytes throughout the operation. Record a digest for every transport.
  A project can switch transports on the next deployment.

~~~json
{"source":{"type":"git","url":"https://example.org/team/apps.git","ref":"main","path":"packages/budget/resource"}}
~~~

~~~json
{"source":{"type":"https","url":"https://example.org/releases/budget.zip"}}
~~~

- Require index.json at the package root. Its id must equal the target id.
  When the caller only has a remote URL, validate can first discover the id via
  POST /api/resources/validate. Return a resolved commit or digest to pin deploy.
  Repeat validation on deploy. A moving source must never silently change the
  package the caller approved.
- Keep project.json and resources/{id}/ as the Git-friendly published state.
  A create defaults the prefix to the id, subject to project validation.
  Updates preserve the existing prefix, storage binding, default and permissions.
  Reject collisions and unauthorized changes. Externally linked resources stay
  read-only through this API until explicitly imported. Never write through a link.
  A package cannot choose a host data path or grant itself cross-resource access.
- Keep operation records, previous snapshots, locks and temporary files outside
  the published tree. Keep credentials and user data separate. Never pack them
  into the release. Retained databases require explicit approval before a new
  installation can reattach them.

### Concurrency and results

Use [HTTP preconditions](https://www.rfc-editor.org/rfc/rfc9110.html#section-13)
and [428](https://www.rfc-editor.org/rfc/rfc6585#section-3). Create with
If-None-Match: *. Replace or delete with If-Match and the exact strong ETag read
by the author. Store the base tag per instance and resource outside the package.
Never silently fetch a newer tag and retry an overwrite. Issue a new revision
on recreation, even when bytes match. Git commits describe source provenance.

Authorize before fetching. Check conditions on admission and again under the
project write lock before applying. Serialize commits across resource IDs because
routes, schema and project.json are shared. Revalidate against the latest project
under the lock. Detect offline file changes against the last committed snapshot
and require reconciliation. A managed project must have one writer during apply.

- Return 200 for successful synchronous validation and 202 with Location for
  queued work. Persist operation state before acknowledging it. Support a
  caller-scoped idempotency key and reject reuse with different input.
- Return 400 for malformed requests, 401/403 for authorization failures, 404
  for missing info, 409 for project conflicts, 412 for stale conditions, 428
  for missing conditions, 413 for size limits and 422 for invalid declarations.
  After 202, report the corresponding failure in the job result. Polling a
  failed job still returns 200. Include stage, stable error code, relative
  file, diagnostic and recovery status. Redact secrets and host paths.
- Validation covers package checks and isolated project compilation. It cannot
  guarantee live connector readiness. Report which checks ran. Never run
  uploads, event triggers, migrations or live writes during validation.

## Activation and recovery

1. Receive into private staging. Freeze the validated bytes. Build a proposed
   project view with the new binding and all unchanged resources. Validate
   routes, dependencies, form types, worker grants, SQL and GraphQL composition.
   Preserve relative external bindings when constructing this view.
2. Journal the pending change and last good snapshot before altering active
   files. Use the existing frontend-only path when eligible. Include a check
   that the new URL and compiled revision are served.
3. For backend changes automate a controlled restart of the same instance.
   Pause event processing and quiesce writes before taking consistent backups.
   Cover SQLite, generated dbt models, connector configuration, shared Hasura
   metadata and compiled output. Reject destructive migrations and unsupported
   external side effects. Keep automatic candidate promotion disabled.
4. Check service health, schema queries, registered forms and application route
   before committing the new active revision. Resume event processing once.
   On failure restore files, bindings, compiled state and affected local data,
   then verify the old revision. If recovery fails, report degraded status and
   block further writes. Do not promise rollback of external systems.
5. On process restart recover unfinished transactions before accepting writes.
   A directory rename alone cannot commit project.json and multiple directories.
   Test interruption at every transition. Preserve the last confirmed revision
   and operation result across a normal restart.

For an empty managed instance serve the management API and an empty list.
Defer launching data services until needed. First install sets defaultResource.
Reject removing the default while other resources remain until a replacement is
selected. Last removal returns to empty mode. Reject deletion with unresolved
dependencies. Keep the existing application project validation strict.

## Delivery sequence and test gates

Each increment starts with failing contract tests. Use fixtures and mocked
lifecycle calls before exercising a live service. Never deploy test resources
into an operator project implicitly.

1. **Local vertical slice.** Authenticated listener, list/info, ZIP validation,
   deploy/delete, operation polling and CLI against a populated project.
   Support UI-only changes first. Explicitly reject changes requiring backend
   restart until step 2. Verify two writers with the same ETag yield one commit,
   invalid uploads preserve the URL, and an earlier revision survives restart.
2. **Full lifecycle.** Empty mode, backend activation and crash recovery.
   Test first install, a UI-only project without Hasura subgraphs, SQLite forms,
   dbt, external source errors, schema failure, duplicate event prevention,
   default conflicts and last deletion. Verify unrelated resources and stored
   rows after recovery. This is the minimum for general local deployment.
3. **Remote sources.** Add Git and HTTPS using the same staged package checks.
   Test a monorepo subdirectory, moving refs, digest mismatch, network limits,
   redirects and identical artifacts from different transports.
4. **Public service gate.** Enforce tenant and resource ownership, separate
   public viewing from deployment rights, isolate storage and execution,
   restrict outbound connections and secret access, and enforce quotas.
   Verify cross-tenant denials and a shareable URL from a separate session.
   Public publishing stays disabled until these checks pass.

For step 1 enforce an explicit release file allowlist, reject path escapes,
links, duplicate names and excessive expansion, and never invoke uploaded build
scripts. Audit SQL, dbt templates, connectors and event declarations individually.
Disable unsupported execution paths for untrusted authors. Worker isolation alone
does not protect backend execution. For step 3 use restricted fetch workers,
approved protocols and origins, destination checks on every redirect, and no
ambient credentials, Git hooks or submodules. See the OWASP guidance on
[uploads](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
and [server-side fetching](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).
