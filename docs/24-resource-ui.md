# Build a web UI for a resource

Build **every new resource UI in React inside ResourceWorker**. Use
[$create-react-resource-ui](../.agents/skills/create-react-resource-ui/SKILL.md)
even for a single button, static page, game, table or chart. JSON registers
the interface and mounts the worker. Put layout, interaction and data access
in the resource's React code.

To embed another resource's React output, follow the
[slot author guide](resource-slots.md). It includes a runnable shop with
independent basket controls and conditional offers.

Use React inside `ResourceWorker` for every screen. Declare a single `ui` object
in the resource’s `index.json`. Its `script` and optional `styles` paths are relative
to the resource directory. All routes share this Worker. Component trees,
`$file` wrappers and declarative UI actions are rejected. Keep layout, state,
events and data access in the resource.

**Use trusted resources.** The Worker and Shadow DOM separate execution and
presentation. They do not guarantee confidentiality for untrusted code.
The host applies resource CSS verbatim, including external URLs. The sample
gateway sets a CSP on the Worker script only. SES cannot control CSS loaded by
the host or bound the script’s CPU and memory consumption.

## React capabilities

Check this table **before choosing a design or dependency**. React renders
into Happy DOM in an SES compartment. Only a filtered copy of the body
reaches the browser. A React component can mount successfully in the Worker
even when the user sees nothing. The limits below belong to this runtime.
See [the exact DOM and event lists](#what-reaches-the-page).

| Author needs | Works in the current runtime | Limit to disclose if relevant |
| --- | --- | --- |
| Local state and logic | Function components, props, hooks, reducers, effects, context, timers and bundled pure JS utilities | State resets on remount. Worker globals, IndexedDB and BroadcastChannel are unavailable. |
| A dashboard or table | JSX lists, tables, conditional rendering, pagination and button-driven sorting | Unknown tags remove entire subtrees. Large mutation batches can terminate the Worker. |
| Clicks and focus | Native buttons, React click delegation, supported mouse and focus events | No keyboard, pointer or wheel event forwarding. Coordinates and modifiers are unavailable. |
| Editing and saving | Discrete choices, steppers and buttons posting typed JSON | Experimental text input and host-mediated file selection. No selects or DOM forms. The Form API accepts data independently of which controls can render. |
| Graphics and charts | Inline SVG shapes and text, JSX geometry and handlers on groups | Canvas, image elements, embedded frames and SVG external references are unavailable. |
| Layout and styling | CSS Modules, classes, media queries and CSS animations | Inline style, head injection, live DOM measurements and host imperative methods are unavailable. |
| Navigation and sharing | Local React views and resource entry routes | Relative resource links stay local. Absolute URLs and application links require confirmation. Programmatic navigation stays within the current prefix. |
| Remote data | Mediated GraphQL queries, role-visible introspection and exclusively owned Form API types | Dependency membership grants no cross-resource data reads. No arbitrary targets or shared form types. |
| Third-party components | Bundled dependencies using supported elements and events | Libraries relying on browser layout, portals outside the observed body, injected styles, dynamic chunks or unsupported APIs need adaptation. |

## Report a limitation

Tell the resource author **as soon as a limit affects the request**. Repeat
unresolved gaps in the final answer, even if the remaining features work.
Use the author's language.

1. Name the requested behavior and what the user would see or lose.
2. Identify the boundary and evidence. Distinguish a documented restriction
   from a suspected library incompatibility. For uncertainty, check the filter,
   reproduce in Datapath and compare the actual shadow tree and event behavior.
3. Explain what still works, the closest supported React solution and its
   trade-off. Obtain agreement before substituting different behavior. Continue
   independent parts of the request.
4. If full support needs runtime work, name the specific missing capability.
   Keep that change separate. Never relax SES, CSP or the host filters, inject
   code into the page or fall back to another renderer.

### Experimental text input

Use React `value` and update state synchronously in `onChange`.
The browser sends the current text and an edit counter on native `input`.
The Worker mirrors assignments to the live value property. The host ignores
outdated replies and skips equal values to preserve the caret. Asynchronous
state updates can revert edits. Text transformations may move the caret.
Selection, composition events, keyboard events and other input types are
outside this experiment. Use ordinary test text only.

## Wire up a resource

The [React example](../examples/basic/react_demo/) includes
source files and compiled assets. Keep the build tool and tests outside the
resource.

1. Choose a directory for the root package, such as `app/` in the
   [shop example](resource-slots.md#run-the-shop). Pass this directory as
   `--resource`. The UI opens at the [runtime mount](09-source-lifecycle.md#compiled-routing-contract).

2. Declare the UI in the package's `index.json`. The React example uses
   the following fields.

   ```json
   {
     "manifestVersion": 1,
     "version": "0.1.0",
     "id": "react_demo",
     "storage": { "driver": "sqlite", "path": "react_demo.sqlite" },
     "hasura": "hasura/subgraph.json",
     "dataTypes": [{
       "type": "react_demo_selection",
       "schema": "schemas/selection.json",
       "table": "selection_events"
     }],
     "queries": [{ "id": "rates", "file": "graphql/rates.graphql" }],
     "ui": { "script": "ui/bundle.js", "styles": "ui/bundle.css" }
   }
   ```

3. Supply the assets in the package’s `ui/` directory. Both paths resolve relative
   to the resource directory and must stay inside the resource. Each file must be UTF-8
   and at most **800,000 bytes**. Omit the entire `styles` property for an
   unstyled component. Datapath embeds the file contents in the compiled
   interface. The author builds JSX, TypeScript, CSS Modules and dependencies
   before compilation.

### Create a starter resource

Run `datapath init ./resource` in the author workspace. The destination
must be new or empty. Without a directory argument the CLI uses the
current directory. It creates `index.json` with ID `main` and a ready-built
React screen in `ui/`. Choose a stable resource ID before the first launch.
Edit `ui/app.tsx` and `ui/app.css`, then rebuild `ui/bundle.js` and
`ui/bundle.css`. Keep build tools outside the package.

In this repository, `node examples/basic/build-resource-ui.mjs` rebuilds the
CLI template, Personal Budget, Table Browser and Uploader. Rebuild a generated
starter separately after editing it.

## Write the UI

### React and CSS Modules

The [pricing component](../examples/basic/react_demo/ui/plan.jsx)
uses React state, delegated `onClick` handlers and inline SVG. A minimal entry
point using its [CSS module](../examples/basic/react_demo/ui/plan.module.css)
looks like this.

```jsx
import { useState } from "react";
import { createRoot } from "react-dom/client";
import styles from "./plan.module.css";

function Counter() {
  const [count, setCount] = useState(0);
  return (
    <article className={styles.card}>
      <button onClick={() => setCount(n => n + 1)}>Count: {count}</button>
    </article>
  );
}

createRoot(document.body).render(<Counter />);
```

Build one self-contained browser script with React and ReactDOM bundled.
The dedicated Worker runs SES lockdown, then creates Happy DOM and evaluates
the bundle in the same SES compartment. Both `globalThis` and `window.global`
refer to the compartment. The script has a virtual `window` and `document`,
the mediated `fetch`, callback timers and selected web APIs. Native Worker
messaging, IndexedDB and BroadcastChannel are unavailable. Use `window` for DOM
constructors. Do not rely on mutating built-in prototypes, loading external
chunks, module imports or a pre-existing `#root`. If evaluation fails, the
runtime stops the resource without retrying outside SES.

From the repository root, install the frontend dependencies once, then run
the [example builder](../examples/basic/build-react-demo.mjs) after each
change to the JSX or CSS module.

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
pnpm --dir runtime/frontend typecheck
node examples/basic/build-react-demo.mjs
mkdir -p .datapath-data/resource-store
datapath validate --resource examples/basic/react_demo --resource-store .datapath-data/resource-store --json
```

Ship both generated files, `bundle.js` and `bundle.css`, together. The
builder rewrites class names in both. Editing the sources alone leaves
the previous bundle active.

### Read the resource’s GraphQL data

The example includes a [dbt model](../examples/basic/react_demo/dbt/models/plan_rates.sql)
and [Hasura subgraph](../examples/basic/react_demo/hasura/subgraph.json).
The builder imports the GraphQL document as text. Use the same relative
endpoint in the Worker as in the browser.

```js
const response = await fetch("/graphql", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ query: "{ react_demo__pricing__plan_rates { price } }" }),
});
if (!response.ok) throw new Error(`HTTP ${response.status}`);
const { data, errors } = await response.json();
```

The Worker sends the URL, method and body to the host via Threads. The host
checks every operation in the document, even when an operation name is supplied.
Only queries are allowed. Every data root field must match the rendering resource’s
compiled subgraph prefix, including fields reached
through fragments or aliased in the response.

Hasura validates nested selections, filters, sorting and other arguments against
the schema and role permissions. The compiler rejects relationships to models
or commands in another subgraph. Relationships within the same subgraph work.

Use the literal paths `/graphql` and `/api/forms`. The host adds the runtime mount after checking access. The host ignores custom headers,
uses browser-managed credentials only for same-origin requests after policy checks, and refuses redirects. Invalid JSON or syntax returns 400,
policy violations 403, other methods 405, bodies over 65,536 UTF-16 code units
413 and network failures 502. The parser accepts up to 4,096 tokens. Check both
the HTTP status and GraphQL errors. The response carries status, content type
and text body. Streaming and cancellation through a caller signal are unsupported.

### Worker permissions

Every ResourceWorker can query `__schema` and `__type` through the same
`POST /graphql` bridge, even without a subgraph or grants. These two root
fields expose the schema visible to the active Hasura role. This includes
names, descriptions and defaults from other resources. Keep secrets out of
schema metadata. Visibility does not authorize data reads. The host checks
every other root in the same request independently, including aliases,
fragments and other operations.

For example, to inspect a known type, pass its GraphQL name as `name`.

```graphql
query Inspect($name: String!) {
  __type(name: $name) {
    fields(includeDeprecated: true) { name }
  }
}
```

Check the HTTP response, GraphQL errors and the returned type before using
the fields. A null type or incomplete response cannot confirm field absence.

Declaring a dependency or a link never expands the rendering Worker's query permissions.
A resource cannot grant itself access.

Resources with exclusively owned form types can render `<input type="file">`.
Read `event.currentTarget.files[0]` in React `onChange`. It contains only
`name` and an opaque `key`. Call `await window.uploadFile(type, field, key)`
and check the returned Response. The host submits one file to `/api/forms`
as multipart with the explicit form type. Replacing the selection or removing
the input invalidates its key. Keep the input mounted until submission finishes.
Ordinary fetch remains JSON-only.

### Write to a resource journal

For persistent input, follow [user changes to source data](21-append-only-field-journals.md#user-changes-to-source-data).
Combine source rows and edits in SQL and fetch the resulting Hasura model
after each acknowledged write. Never merge separate feeds and edits in React.

Register the JSON Schema and persistent table in `dataTypes` as shown above.
Use the [Form API](16-form-api.md) with a JSON object or a nonempty array.

```js
const response = await fetch("/api/forms", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ type: "react_demo_selection", period: "yearly", seats: 5 }),
});
if (!response.ok) throw new Error(`Save failed (HTTP ${response.status})`);
```

Every item needs an explicit string `type` (400 if missing). The host checks
the entire batch before forwarding it. Only types declared exclusively by
the rendering resource are allowed. Unknown, foreign and shared types return
403 because the Form API can write one entity to multiple matching resources.
The server validates the schema. Use the host upload helper for a single file.

The example saves period and seat count together. Each change appends one
row to `selection_events`. The `current_selection` view reads the latest row
by insertion order. Only that view and the rates are published to GraphQL.
The demo shares one selection across clients. It starts with three monthly
seats when the journal is empty. Wait for **Saved** before leaving the page.

## What reaches the page

Each active resource has one Worker and one Happy DOM window per page
session. Shopify Remote DOM sends mutations through Threads and applies
filtered updates to real nodes inside an open Shadow DOM. Repeated slots
share the provider's React tree. Removing a placement releases its branch.
Unmounting the page ends the session and terminates its Workers. Replacing
the page script or stylesheet also restarts the session.

### HTML and filtering

| Feature | Supported values |
| --- | --- |
| Structure | `article`, `aside`, `div`, `footer`, `header`, `main`, `nav`, `section` |
| Text | `b`, `blockquote`, `br`, `code`, `em`, `h1`–`h6`, `hr`, `i`, `p`, `pre`, `small`, `span`, `strong` |
| Lists and tables | `ol`, `ul`, `li`, `table`, `thead`, `tbody`, `tr`, `th`, `td` |
| Controls | experimental text input, scoped file input, `button` with host-enforced `type="button"`, `a` with scoped `href` |
| Shared attributes | `class`, `title`, `lang`, `dir`, `role`, `aria-label`, `aria-hidden` |

An unsupported element drops its **whole subtree**. A comment preserves its
position for later updates. For example, wrapping a supported button in a
`form` hides the button too. Unsupported attributes are discarded individually.
An anchor keeps its text when the filter drops `href`. Attributes such as
`id`, arbitrary `data-*`, `disabled`, `style` and inline `onclick` do not reach
the page. The slot adapter reserves `data-dp-*` for its internal markers.
Use classes for styling and listeners for events. Implement disabled behavior
in your handler. Images, canvas, iframes and custom elements are
outside the current set.

### Resource location

The root Worker has a read-only `window.resourcePath` from startup. It
contains the pathname after the launch prefix, with a leading slash and
without the query or fragment. It preserves percent encoding and trailing
slashes. At the mount itself it returns `/`. For example, `/product/basket`
under `--base-path /product` gives the root `/basket`. The full browser
pathname remains available through `window.location.pathname`.

Choose the page in React. Handle unknown paths before mounting views that
fetch data. The host does not select a page or generate a not-found view.

```jsx
function App() {
  const path = window.resourcePath;
  if (path === "/") return <Catalog />;
  if (path === "/basket" || path === "/basket/") return <Basket />;
  return <p role="alert">Route not found: {path}</p>;
}
```

Embedded providers receive no `window.resourcePath`, page URL or history bridge.
Within a mounted slot, a provider can render a native anchor with a relative
path, query or fragment such as `<a href="?product=42">View product</a>`.
The host resolves it against the current page when inserting the anchor or
updating its `href`. A history change alone does not recalculate existing links.
The destination must remain in the page resource, even for nested slots.
Absolute URLs, leading slashes, backslashes, other resources and reserved
endpoints lose `href`. Put the anchor inside the placement. Clicks in a slot
cannot activate an enclosing page anchor. Use buttons for embedded actions.

For standalone pages, the host provides the current URL before the page script runs. Use `window.location`,
`location.assign`, `location.replace`, `history.pushState` and `history.replaceState`.
The path reflects navigation before `popstate` and `hashchange` listeners
run. Read it again in those handlers. After `pushState` or `replaceState`
it updates synchronously. Update React state explicitly because these writes
do not dispatch `popstate`.
The host validates URL writes and anchor destinations on insertion and update.
Programmatic navigation stays within the current prefix.

Only the root resource handles page URLs under the runtime mount. A
dependency ID neither creates a page nor reserves a path. The root chooses
where to place [slot contributions](resource-slots.md). For example, the
shop selects the basket page in React and hosts the shopping list there.

```jsx
<a href="./basket">View basket</a>
```

From the catalog at `/store/`, that link opens `/store/basket`. From a
product page at `/store/product/42`, use `../basket`. A plain link to `/`
returns to the application root. Query parameters and fragments are
preserved. Keep secrets out of URLs. The `resource` query parameter is
reserved. Navigation grants no additional data access.

Use an explicit scheme to open a website or an application through the host dialog.

```jsx
<a href="https://example.org/docs">Docs</a>
<a href="vscode://file/Users/example/project/">Open in VS Code</a>
<a href="mailto:example@example.org">Email</a>
```

Absolute URLs, including same-origin addresses, and network paths such as
`//example.org/path` require confirmation. Same-origin destinations still
follow the resource scope checks above. Relative paths, query strings and
fragments use scoped navigation directly. Worker location and history remain
scoped to the current resource.

For links requiring confirmation, the host renders a focusable control without an active `href`.
Click or press Enter to inspect the full normalized URL. Cancel or Escape
dismisses the dialog. OK hands the displayed URL to the browser using
`target="_blank" rel="noopener noreferrer"`. An application link depends on
the local protocol handler and browser policy. The browser may prompt again
or decline to open it. A local path refers to the browser user's machine.

The host rejects credentials, control characters, executable and embedded
document schemes such as `javascript:`, `data:` and `blob:`, and common
browser-internal schemes. Keep private data out of links to other applications.

For internal links, verify the rendered `href` in the host Shadow DOM and follow the link.
Check the destination URL including query and fragment. A Worker DOM
snapshot alone cannot confirm that the host accepted the link.


Location writes are same-document navigation. Reload, programmatic history
traversal and restoring history state objects are unsupported.

### Events

The host captures `click`, `dblclick`, `mouseenter`, `mouseleave`, `mouseover`,
`mouseout`, `focus`, `blur`, `focusin` and `focusout` at the resource root.
It sends the target path and ID, event type, bubbling and cancellation flags,
and numeric detail. Happy DOM dispatches a new mouse or focus event at that
target. React handlers work through normal delegation, including a handler
on an SVG group whose child was clicked. A stale event is dropped if the
target has changed.

Keyboard, pointer and wheel events, coordinates and modifier keys
are outside this protocol. Worker-side `preventDefault()` cannot cancel the
original browser event. Layout measurements and focus in Happy DOM do not
reflect the live page. Remote DOM method calls are unsupported.

### CSS

Use `styles` for plain CSS or compiled CSS Modules. Only the body tree
is observed. Styles injected into the Worker's `head` stay there. The host
inserts the supplied stylesheet directly into the shadow root. Select the
elements you render rather than `html` or `body`.

Each instance has its own selector scope. The inner wrapper sets
`all: initial; display: block; direction: ltr; unicode-bidi: isolate`.
Set the base font and colors on your own wrapper. CSS custom properties
can still inherit, and `rem` follows the page root. The host creates a
stacking context with `isolation: isolate`. It allows `:host`, media queries,
animations and fixed positioning. Content can extend outside the resource.

### Inline SVG

Use JSX `<svg viewBox="0 0 360 148">` or create SVG nodes with
`document.createElementNS("http://www.w3.org/2000/svg", "svg")`. The
[seat chart](../examples/basic/react_demo/ui/plan.jsx)
computes bar geometry in JSX and handles selection on each `g`.

| Feature | Supported values |
| --- | --- |
| Elements | `svg`, `g`, `path`, `circle`, `ellipse`, `rect`, `line`, `polygon`, `polyline`, `text`, `tspan`, `title`, `desc` |
| Geometry | `viewBox`, `points`, `d`, `transform`, `x`, `y`, `x1`, `x2`, `y1`, `y2`, `cx`, `cy`, `r`, `rx`, `ry`, `width`, `height` |
| Appearance | `fill`, `stroke`, `color`, `stroke-width`, `stroke-linecap`, `stroke-linejoin`, `fill-rule`, `opacity`, `fill-opacity`, `stroke-opacity`, `font-size`, `text-anchor` |

SVG attributes also undergo value checks. Use numbers or lengths with
`px`, `em`, `rem` or `%`, plain colors or `currentColor`, and standard
path commands. URL paints, `use`, `image`, `foreignObject`, scripts and SVG
animation elements are filtered. The separate CSS file follows the CSS
rules above.

## Verify and troubleshoot

1. Validate paths and declarations with the CLI. Validation does not execute
   the JavaScript or report every filtered element.
2. Check `datapath status --instance NAME --json` before restarting the selected
   instance with its [explicit launch arguments](09-source-lifecycle.md).
3. At the React demo root, select five seats and check for **$60** monthly, then
   **$600** yearly. Wait for **Saved**, reload and verify that the yearly
   five-seat selection is restored.
4. For missing content, inspect the host's shadow root and check the first
   missing ancestor against the tables above. For missing styles, verify
   the compiled CSS and the rendered class names.
5. For **Resource worker failed**, check the bundle entry point and the size
   of each update. A mutation batch exceeding 100,000 characters in its
   JSON representation stops the Worker. Split large updates or paginate.
   The Worker CSP blocks direct network connections and nested workers. The runtime
   disables Happy DOM script evaluation and external script, CSS and iframe
   loading.

These limits describe the current implementation. See the
[host filter](../runtime/frontend/packages/ui-runtime/src/resource-worker-dom.ts),
[Worker entry](../runtime/frontend/packages/ui-runtime/src/resource-worker-entry.ts)
[fetch policy](../runtime/frontend/packages/ui-runtime/src/resource-fetch.ts)
and [style mount](../runtime/frontend/packages/ui-runtime/src/resource-worker-styles.ts)
when checking a different runtime revision.
