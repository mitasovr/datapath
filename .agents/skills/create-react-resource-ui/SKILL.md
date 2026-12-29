---
name: create-react-resource-ui
description: Use for every Datapath resource UI request, even without React keywords. Create or change pages, dashboards, tables, charts, forms, games and interactions using React in ResourceWorker. Diagnose SES, Remote DOM, build, GraphQL and Form API limits and explain them to the author. Excludes the runtime host UI.
---

# Build a React UI for a Datapath resource

Use React inside `ResourceWorker` for every screen. Declare a single `ui` object
in the resource’s `index.json`. Its `script` and optional `styles` paths are relative
to the resource directory. All routes share this Worker. Component trees,
`$file` wrappers and declarative UI actions are rejected. Keep layout, state,
events and data access in the resource.

Write UI text, errors, accessible names, code and tests in English per
`AGENTS.md`. The author's language applies to conversation. Check the changed
source and the compiled UI before handing it over.

For changes to Table Browser, including provider names and labels, also use
[use-table-browser](../use-table-browser/SKILL.md).

## Keep resources independent

Apply [resource independence](../../../docs/05-resource-model.md#resource-independence)
before editing any resource. Never adjust one resource's code for another
resource's identity or private schema, in either direction. Resolve authorized
bindings from project configuration. Do not select labels, queries, behavior
or optimizations by peer name, ID, route or exact root. Check existing branches
and the built bundle. Test a substitute peer and no binding. If a common
contract is missing, discuss the gap with the user before changing it.

## Compose independent UIs with slots

Use slots when a separately installable resource owns an interaction or shared
state and another resource decides where to show it. Keep ordinary local
components in the same tree. Follow the [shop example](../../../docs/resource-slots.md)
for JSX, builds and the four dependency combinations.

- Declare exact names under `ui.slots.hosts` on the consumer and
  `ui.slots.provides` on the provider in each `index.json`. Both are arrays.
  All reachable resources can match. Slots grant no data access.
- Import from `@datapath/ui-runtime/slots`. Mount one React tree per resource.
  Put standalone content in `ResourcePage` and sibling `SlotProxy` elements
  outside it. Lift shared state above proxies. Read `useSlotContext()` inside
  the repeated child and return null for inapplicable context.
- Place `Slot` with a declared name and stable list keys. Pass only public JSON
  fields via `context`. Local fields shallowly override `Slot.ContextProvide`
  values. Wrap `Slot.Content` for conditional decoration or use `Slot.Each`
  for one wrapper per nonempty provider. Supply optional fallback on `Slot`.
- Validate the selected root. Inspect DP108 for unmatched providers and DP109
  for possible cycles. A provider ID cannot repeat along one placement path,
  even under another name. Repeating it on sibling cards is valid.
- Verify absent, substitute and simultaneous providers. Check empty and delayed
  output, keyed reordering, independent cleanup and shared counters. Opening
  another page starts a new session. Keep embedded controls independent of
  page location and never rely on in-memory state surviving navigation.

## Check feasibility and tell the author

Before implementation, map each requested interaction to the
[capability matrix](../../../docs/24-resource-ui.md#react-capabilities).
Check uncertain library dependencies against the actual host filter, event
bridge and SES environment. A successful build alone proves no UI behavior.

When isolation limits the result, [tell the author](../../../docs/24-resource-ui.md#report-a-limitation)
as soon as discovered and again in the final response, in their language.
Name the affected behavior, observed evidence or documented constraint,
what still works, and the closest supported React option with its trade-off.
Get agreement before changing the requested behavior. Continue independent
work. If nothing equivalent exists, name the missing runtime capability.
Never silently drop functionality, weaken SES or CSP, bypass fetch, extend the
host or switch renderers as a workaround.

## Decide where persistent state lives

Apply [user changes to source data](../../../docs/21-append-only-field-journals.md#user-changes-to-source-data)
before choosing storage or Worker grants. Append user input through Form API
to the owning journal. Have a resource SQL model combine edits with live or
imported rows and expose the result through Hasura. Render that projection
and re-read it after saving. Keep ephemeral UI state local. If a driver lacks
this capability, report the gap instead of moving the join into React.

## Scope the resource

Follow the repository task tracker, test plan and instance rules. Identify the target project, resource ID, route prefix, and requested interactions. Check the existing manifest and data contracts before adding dependencies or storage. Keep local-only state local. Include reads or writes only when needed.

Use [react_demo](../../../examples/basic/.datapath/resources/react_demo/) as a working example. Its pricing model, shared selection and route are specific to that demo. The [UI guide](../../../docs/24-resource-ui.md) describes the runtime limits.

## Wire the interface

- For a new resource, register its path and unique prefix in the project's `project.json`. Preserve the existing default. For an existing resource, preserve routes and unrelated declarations.
- Set `ui` directly in `index.json`. See the [manifest](../../../examples/basic/.datapath/resources/react_demo/index.json).
- Compose the entire screen in JSX. Use this index fragment.

```json
{"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}
```

Paths resolve relative to the resource directory and must stay inside the resource. Omit `styles` if no CSS is emitted. The compiler supplies inline source, styles and access metadata. Keep JSX, CSS Modules, query documents and generated browser assets in the resource. Keep build helpers, tests and dependency installation outside it.

## Write for the isolated DOM

Use ordinary React and ReactDOM. Mount once with `createRoot(document.body).render(<App />)`. Use hooks, class names and delegated handlers such as `onClick`. No event bridge, special refs or custom renderer is needed. See [plan.jsx](../../../examples/basic/.datapath/resources/react_demo/ui/plan.jsx).

- The Worker runs SES lockdown and evaluates Happy DOM and the bundle in a compartment. Use the supplied `document`, `window` and mediated `fetch`. Avoid global prototype patches, native Worker messaging, shared storage, external scripts and dynamic imports. Never fall back to executing the bundle on the host. A standalone preview may use synthetic data for debugging.
- Shopify Remote DOM mirrors the body into a filtered Shadow DOM. Check the [host filter](../../../runtime/frontend/packages/ui-runtime/src/resource-worker-dom.ts) before choosing controls. An unsupported wrapper hides its subtree. Prefer buttons and supported HTML. Form API submissions do not require a DOM form. Text input is experimental. File selection requires an exclusively owned form type. Canvas, image tags, inline styles and disabled attributes are unavailable. Guard actions in handlers.
- Use supported mouse and focus events. Avoid keyboard or pointer-specific logic, coordinates, live layout measurements and imperative DOM calls. Keep stable keys and verify clicks after conditional updates. For charts, render supported inline SVG in JSX and handle clicks on the group or shape.
- Import `*.module.css` and use `className={styles.card}`. Set base font, colors and spacing on a rendered wrapper. Styles injected into the virtual head are invisible. Host CSS is applied verbatim, so keep assets local and never put user data in external URLs. SES and Shadow DOM alone do not ensure confidentiality.

## Resource links

Use a plain `<a href>` for user navigation to another registered resource root. Keep `location` and `history` writes within the current resource prefix.
Use the configured `resources[].prefix`, for example `<a href="/tasktracker?detail=DP-0FCDB#notes">Open task</a>`.
Query parameters and fragments are allowed. The host strips `href` for unknown roots,
subpaths of other resources, external origins and the reserved `resource` query parameter.
Verify the link in the host Shadow DOM and click through. See [resource location](../../../docs/24-resource-ui.md#resource-location).

## Read and write through fetch

Use literal relative endpoints, JSON and POST. The [host policy](../../../runtime/frontend/packages/ui-runtime/src/resource-fetch.ts) ignores caller headers, uses same-origin credentials, rejects redirects and limits request bodies to 65,536 UTF-16 code units. Handle non-2xx responses before decoding success data. Show loading, empty and error states.

### Worker permissions

Every ResourceWorker may query `__schema` and `__type` on `/graphql`, even
without a local subgraph or grants. They expose metadata for the active
Hasura role, including models the Worker cannot read. Keep secrets out of
schema descriptions and defaults. Never derive data permissions from
introspection or add these two fields to `workerQueryFields`. Verify
optional fields through `__type` before using them. Surface HTTP, GraphQL
and incomplete metadata errors. Never parse error text to infer support.

The project owner may grant additional exact GraphQL query roots via
`resources[].workerQueryFields` in `project.json`. Read the list from
`window.workerQueryFields`. The host checks aliases and fragments against
the original grants. A resource cannot grant itself access. Never add a
cross-resource grant without authorization.

Resources with exclusively owned form types can render `<input type="file">`.
Read `event.currentTarget.files[0]` in React `onChange`. It contains only
`name` and an opaque `key`. Call `await window.uploadFile(type, field, key)`
and check the returned Response. The host submits one file to `/api/forms`
as multipart with the explicit form type. Replacing the selection or removing
the input invalidates its key. Keep the input mounted until submission finishes.
Ordinary fetch remains JSON-only.

### GraphQL

When changing Hasura metadata, follow [publish-resource-graphql](../publish-resource-graphql/SKILL.md). Reuse published fields and permissions. Keep model and command relationships inside the subgraph. Store reusable queries as `.graphql` files, declare them in the manifest and import them as text in the bundle.

```js
import query from "../graphql/rates.graphql";

async function load(variables = {}) {
  const response = await fetch("/graphql", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const { data, errors } = await response.json();
  if (errors?.length || !data) throw new Error("Cannot load data");
  return data;
}
```

Derive the root prefix from the declared subgraph name and GraphQL scope, `<name>__<scope>__`. The host checks every operation, alias and root fragment. All operations must be queries and every data root field must belong to this resource or match an explicit project grant. Supply `operationName` for multiple operations. Hasura validates nested selections, filtering and ordering. The parser limit is 4,096 tokens. Paginate large results.

### Form API

Use the [Form API contract](../../../docs/16-form-api.md). Declare storage, a schema, a table and a unique `dataTypes` entry. The compiler derives `workerFormTypes`. Shared types can fan out to multiple resources and are blocked. Every item in a nonempty JSON batch must pass the same check. For a single file use the host upload helper.

```js
async function save(period, seats) {
  const response = await fetch("/api/forms", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type: "react_demo_selection", period, seats }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}
```

Replace the example discriminator and fields with the target contract. Missing types yield 400, foreign or shared types 403. Surface server validation failures. Leave UUID and created_at generation to the server.

For every journal follow the [mandatory dbt macro workflow](../../../docs/21-append-only-field-journals.md#required-approach-for-all-journaled-tables). Stop and agree on the solution with the human if the predefined macros cannot cover any requirement. For SQLite and [DuckDB](../../../docs/16-form-api.md#duckdb-contract-for-resource-authors), use a persistent [datapath_table](../../../examples/basic/.datapath/resources/react_demo/dbt/models/selection_events.sql) with the shared dbt package. Append events and project current state through a [view](../../../examples/basic/.datapath/resources/react_demo/dbt/models/current_selection.sql). Decide whether state is shared or keyed per entity. Publish only what the UI reads. Restore state without writing on mount. Serialize rapid edits, acknowledge only the latest confirmed choice and offer retry on failure. Avoid blind retries of non-idempotent writes.

## Build and verify

Adapt the [esbuild helper](../../../examples/basic/build-react-demo.mjs) outside the resource. Adjust the UI directory, entry point and paths to the frontend workspace. Bundle React and ReactDOM into one minified production browser script with automatic JSX, CSS Modules and the GraphQL text loader. Avoid external chunks. Rebuild after changing source, CSS or query documents. Ship the generated JS and CSS together, each at most 800,000 UTF-8 bytes.

For every resource UI change in this repository, run
`pnpm --dir runtime/frontend typecheck` before handoff. Fix diagnostics
without weakening strict checks. The command checks TypeScript and TSX,
including nested UI modules. JSX and JavaScript still need build and
behavior checks. When adding a new resource location, verify that its
TypeScript files appear in the [compiler input list](../../../docs/10-testing.md#frontend)
and update the resource UI configuration if needed.

For the reference project, run from the repository root. Install dependencies only if needed.

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
pnpm --dir runtime/frontend typecheck
node examples/basic/build-react-demo.mjs
datapath validate --project examples/basic/.datapath --json
pnpm --dir runtime/frontend test resource-fetch resource-ses resource-worker
```

Substitute the actual builder and project paths. Inspect the compiled interface and verify the assets match the source build. Keep each serialized mutation batch within 100,000 characters.

Use the existing healthy instance bound to the target project per repository instructions. Verify the actual route inside Datapath. Inspect the shadow root, test styling and clicks after updates, and confirm the expected totals or other visible results. For persistence, use authorized test data, confirm the journal and reload after acknowledgement. Test failure and retry with a simulated response. Check foreign access with mocked network calls and assert no request is forwarded. Report what was verified, any untested paths and any shared state changed during verification.
