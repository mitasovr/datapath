# Standalone CLI publishing

Use the author's workspace and installed CLI. The author can work offline
until server validation. The operator owns the running instance, its project,
credentials and data. A local CLI on a different machine cannot reach this
loopback-only service. Never copy the operator's project into the workspace.

## Identify the target

1. Check `datapath --version`, `datapath manage --help` and
   `datapath manage deploy --help`. If manage is missing, report that the
   installed CLI needs a version with management support. Continue offline.
2. With an existing listener use its supplied environment. Check whether
   `DATAPATH_MANAGEMENT_TOKEN` is set without displaying it. The CLI uses
   `DATAPATH_MANAGEMENT_PORT` (default 3282) or `datapath manage --port PORT list`.
   Use the same port for all calls. Only serve accepts --instance.
3. Run `datapath manage list`. Check the application URLs against the requested
   target. For a local operator also check `datapath instances list --json` and
   `datapath status --instance NAME --json`. A healthy application and a
   reachable management listener are separate checks. Resolve ambiguity before
   sending files. If the listener is absent, see [operator setup](#operator-setup).
4. Choose a stable lowercase id matching `[a-z][a-z0-9_]{0,127}`. For an update,
   run `datapath manage info my_app` before editing, compare the returned
   revision with the author's recorded base and keep that exact revision.
   If the source predates the current deployment, reconcile it first.
   Do not assume the URL prefix equals the id.

## Create the author workspace

In a fresh author directory keep package.json, lockfile, tests and build
tooling beside resource/. In existing projects reuse the trusted toolchain and
source layout. Never overwrite an existing resource directory. Pick one starter.

### UI only

Use the CLI's prebuilt React starter in a fresh scratch directory. Copy just
the starter resource. Do not start the generated project.

```sh
datapath init ./starter
cp -R ./starter/.datapath/resources/main ./resource
```

Set resource/index.json to the following, substituting the chosen id.

```json
{
  "manifestVersion": 1,
  "version": "0.1.0",
  "id": "my_app",
  "queries": [],
  "ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}
}
```

Edit resource/ui/app.tsx and app.css. Rebuild before validating any UI edits.
The supplied bundles only represent the unmodified starter. Optional routing
uses `"routing":{"file":"routes.json"}` and a tree such as
`{"version":1,"root":{"id":"root","children":[{"id":"details","path":"items/:id"}]}}`.
All routes use the same Worker.

### Writable SQLite and GraphQL

Copy [assets/pricing](../assets/pricing/index.json) from this installed skill.
Resolve SKILL_DIR to the directory containing the loaded SKILL.md. The example
contains source declarations and JSX. Build it before packaging.

```sh
cp -R "$SKILL_DIR/assets/pricing" ./resource
python3 - <<'PY'
from pathlib import Path
for file in Path("resource").rglob("*"):
    if file.is_file():
        file.write_text(file.read_text().replace("react_demo", "my_app"))
PY
```

Substitute a unique id for my_app. This renames the SQLite file, form type,
dbt project, connector, subgraph and GraphQL roots consistently. Adapt the
schema, dbt models, OpenDD objects, query and UI together for the actual
domain. See [writable resources](resource-authoring.md#declare-a-writable-form-resource).
Never upload example records to a user's live database for testing.

## Build and test

For a fresh workspace with authorized dependency setup, one working build is
shown below. Run the install once. Use ui/plan.jsx for the writable starter.

```sh
npm init -y
npm install --save-dev react@19 react-dom@19 esbuild@0.25.12
npx --no-install esbuild resource/ui/app.tsx --bundle --platform=browser \
  --format=iife --jsx=automatic --minify --define:process.env.NODE_ENV='"production"' \
  --loader:.graphql=text --outfile=resource/ui/bundle.js
```

An imported stylesheet emits ui/bundle.css. Omit styles if none is emitted.
Check the [Worker limits](react-resource-ui.md) and run the author's tests
for normal, empty and error states. Keep secrets and test data out of all
release files. Each must be UTF-8 and at most 800,000 bytes. The release
limit is 256 files and 2,500,000 bytes compressed and expanded.

The CLI selects index.json, declared ui/*.js and ui/*.css, routes.json,
graphql/*.graphql, schemas/*.json, hasura/subgraph.json, dbt/dbt_project.yml,
declared connector YAML under connectors/, each connection’s required configuredCatalog under catalogs/, optional dbt/packages.yml and SQL/YAML under dbt/models. It skips author JSX,
source CSS outside the declared bundle and tests. Do not send symlinks,
arbitrary build scripts, or Git URLs.

## Validate and publish

Run from the author directory. The CLI packages and transfers the directory.
No hand-written ZIP, project.json, runtime checkout or manual restart is needed.

```sh
datapath manage validate ./resource
```

Expect valid=true and the intended id. Validation checks project composition.
It does not execute dbt, exercise GraphQL or render the UI. Stop here for
validation-only requests. For an authorized publication run **one** command.

```sh
# First installation only
datapath manage deploy ./resource --create

# Existing installation only, with the reviewed base saved before editing
datapath manage deploy ./resource --if-match "$BASE_REVISION"
```

The client waits by default. For long operations append --no-wait and poll
`datapath manage operation OPERATION_ID` until succeeded or failed. A queued
job is pending. For a transport retry use the same --idempotency-key provided
on the first attempt and identical input. Check the existing job before retrying.

Read the returned url and revision. Verify `datapath manage info my_app` agrees,
open that URL and exercise the requested behavior, including reload and actual
data reads where relevant. Report untested behavior. Save the new revision
with the target in author-side deployment notes outside resource/. Report the
URL, revision, tests and any limitations. Delete only on explicit request with
`datapath manage delete my_app --if-match "$BASE_REVISION"`. Data is retained.

## Operator setup

Only when operating the requested local instance, check its binding and health
first. Start one listener for an already running populated instance. If starting
a fresh listener without a supplied credential, generate a random secret in
the same shell and keep it out of output. This example starts a UI-only service.

```sh
export DATAPATH_MANAGEMENT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
datapath manage serve --instance local &
```

Wait for the listening message. Run clients in the same environment. A new
shell needs the same token via a secure environment. Never share it in chat.
If already running, reuse the operator's service. For backend packages the
operator must explicitly enable --trusted-backend on serve. This runs dbt with
host privileges and restarts the same instance, temporarily interrupting other
apps. Use only reviewed packages. Automatic watching conflicts with management.
The --disable-watch option persists a setting change. Use only when authorized.
If access is unavailable, state which prerequisite is missing. Do not work
around it by editing instance files or starting another runtime.

## Errors

- Connection refused or 401 — check listener, port and credential environment.
- 409 — inspect prefix conflicts, source drift, linked read-only bindings or
  retained storage. Resolve the cause before repeating.
- 412 — stop. Compare current info and author changes, reconcile with the owner,
  validate again and use the reconciled base. Never silently refresh and retry.
- 428 — choose --create or supply the reviewed revision with --if-match.
- 413 or 422 — check sizes, referenced paths, build outputs, diagnostics and
  whether the package requires trusted backend mode.
- Timeout, 500 or 503 — inspect operation status and current info. Confirm
  whether rollback completed. For incomplete recovery stop writes and involve
  the operator. Do not delete state or retry a failed migration blindly.
