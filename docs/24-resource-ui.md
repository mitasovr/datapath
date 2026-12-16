# Build a web UI for a resource

Start with a JSON interface. Use the built-in components for queries, tables,
forms and charts with Datapath data bindings. See the [resource model](05-resource-model.md#ui-and-visualization)
and [Form API](16-form-api.md).

For a custom, client-side interaction, the web runtime also has an experimental
`ResourceWorker` component. It runs a script in a dedicated browser Worker and
mirrors the supported part of its DOM into the page. The examples below use
local state. The component currently accepts a script and optional CSS only.
It has no input for query results, form submission or shared application state.

**Use trusted resources.** The Worker and Shadow DOM separate execution and
presentation. They do not guarantee confidentiality for untrusted code.
The host applies resource CSS verbatim, including external URLs. The sample
gateway sets a CSP on the Worker script only. Worker globals such as
`BroadcastChannel` and IndexedDB can also be available to same-origin code.

## Wire up a resource

The [React example](../examples/ui-vega/.datapath/resources/react_demo/) includes
source files and compiled assets. Keep the build tool and tests outside the
resource. The steps below reproduce the example in a project that supports
this prototype.

1. Add this entry to the `resources` array in [project.json](../examples/ui-vega/.datapath/project.json).
   Choose a unique prefix. This example opens at `/react-demo`.

   ```json
   { "path": "resources/react_demo", "prefix": "react-demo" }
   ```

2. Select the initial interface in `resources/react_demo/index.json`.

   ```json
   {
     "version": 1,
     "id": "react_demo",
     "queries": [],
     "entrypoint": { "interface": "demo" },
     "interfaces": [{ "id": "demo", "file": "ui/demo.json" }]
   }
   ```

3. Declare the component in `resources/react_demo/ui/demo.json`.

   ```json
   {
     "root": "plan",
     "elements": {
       "plan": {
         "type": "ResourceWorker",
         "props": {
           "script": { "$file": "bundle.js" },
           "styles": { "$file": "bundle.css" }
         },
         "children": []
       }
     }
   }
   ```

4. Supply the files next to `demo.json`. Both paths resolve relative to the
   interface file and must stay inside the resource. Each file must be UTF-8
   and at most **800,000 bytes**. Omit the entire `styles` property for an
   unstyled component. Datapath embeds the file contents in the compiled
   interface. The author builds JSX, TypeScript, CSS Modules and dependencies
   before compilation.

## Write the UI

### Plain JavaScript

For a single script, point `script.$file` directly at `counter.js`. Create
elements using the supplied `document` and append them under `document.body`.
The [counter example](../examples/ui-vega/.datapath/resources/happy_dom_demo/ui/counter.js)
uses the same APIs as this minimal version.

```js
let count = 0;
const button = document.createElement("button");
button.textContent = "Count: 0";
button.addEventListener("click", () => {
  count += 1;
  button.textContent = "Count: " + count;
});
document.body.append(button);
```

### React and CSS Modules

The [pricing component](../examples/ui-vega/.datapath/resources/react_demo/ui/plan.jsx)
uses React state, delegated `onClick` handlers and inline SVG. A minimal entry
point using its [CSS module](../examples/ui-vega/.datapath/resources/react_demo/ui/plan.module.css)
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
The runtime executes the script as a strict function with `window` and
`document` arguments. Top-level module imports, external chunks and a
pre-existing `#root` element are unavailable. Use the supplied `window`
for DOM constructors. `globalThis` belongs to the Worker.

From the repository root, install the frontend dependencies once, then run
the [example builder](../examples/ui-vega/build-react-demo.mjs) after each
change to the JSX or CSS module.

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
node examples/ui-vega/build-react-demo.mjs
datapath validate --project examples/ui-vega/.datapath --json
```

Ship both generated files, `bundle.js` and `bundle.css`, together. The
builder rewrites class names in both. Editing the sources alone leaves
the previous bundle active.

## What reaches the page

Each mount gets its own Happy DOM window. Shopify Remote DOM observes the
body, sends mutations through Threads and applies filtered updates to real
nodes inside an open Shadow DOM. Replacing the script or stylesheet restarts
the Worker and resets component state. Unmounting terminates it.

### HTML and filtering

| Feature | Supported values |
| --- | --- |
| Structure | `article`, `aside`, `div`, `footer`, `header`, `main`, `nav`, `section` |
| Text | `b`, `blockquote`, `br`, `code`, `em`, `h1`–`h6`, `hr`, `i`, `p`, `pre`, `small`, `span`, `strong` |
| Lists and tables | `ol`, `ul`, `li`, `table`, `thead`, `tbody`, `tr`, `th`, `td` |
| Controls | `button` with host-enforced `type="button"`, `a` with no navigation target |
| Shared attributes | `class`, `title`, `lang`, `dir`, `role`, `aria-label`, `aria-hidden` |

An unsupported element drops its **whole subtree**. A comment preserves its
position for later updates. For example, wrapping a supported button in a
`form` hides the button too. Unsupported attributes are discarded individually.
An anchor keeps its text when the filter drops `href`. Attributes such as
`id`, `data-*`, `disabled`, `style` and inline `onclick` do not reach the page.
Use classes for styling and listeners for events. Implement disabled behavior
in your handler. Inputs, images, canvas, iframes and custom elements are
outside the current set.

### Events

The host captures `click`, `dblclick`, `mouseenter`, `mouseleave`, `mouseover`,
`mouseout`, `focus`, `blur`, `focusin` and `focusout` at the resource root.
It sends the target path and ID, event type, bubbling and cancellation flags,
and numeric detail. Happy DOM dispatches a new mouse or focus event at that
target. React handlers work through normal delegation, including a handler
on an SVG group whose child was clicked. A stale event is dropped if the
target has changed.

Keyboard, input, pointer and wheel events, coordinates and modifier keys
are outside this protocol. Worker-side `preventDefault()` cannot cancel the
original browser event. Layout measurements and focus in Happy DOM do not
reflect the live page. Remote DOM method calls are unsupported.

### CSS

Use `styles.$file` for plain CSS or compiled CSS Modules. Only the body tree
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
[seat chart](../examples/ui-vega/.datapath/resources/react_demo/ui/plan.jsx)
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
2. Apply the compiled resource to your instance. For an existing healthy
   `local` bound to this example, check `datapath status --instance local --json`
   before running `datapath restart --instance local`. Use the reported endpoint.
3. On `/happy-dom-demo`, click **Increment** twice and check for **Count: 2**.
   On `/react-demo`, select the fifth bar. Check for five seats and **$60**
   monthly, then **$600** yearly.
4. For missing content, inspect the host's shadow root and check the first
   missing ancestor against the tables above. For missing styles, verify
   the compiled CSS and the rendered class names.
5. For **Resource worker failed**, check the bundle entry point and the size
   of each update. A mutation batch exceeding 100,000 characters in its
   JSON representation stops the Worker. Split large updates or paginate.
   The Worker CSP blocks network connections and nested workers. The runtime
   disables Happy DOM script evaluation and external script, CSS and iframe
   loading.

These limits describe the current implementation. See the
[host filter](../runtime/frontend/packages/ui-runtime/src/resource-worker-dom.ts),
[Worker entry](../runtime/frontend/packages/ui-runtime/src/resource-worker-entry.ts)
and [style mount](../runtime/frontend/packages/ui-runtime/src/resource-worker-styles.ts)
when checking a different runtime revision.
