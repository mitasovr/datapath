# React resource UI

Use React inside `ResourceWorker` for every screen. Declare a single `ui` object
in the resource’s `index.json`. Its `script` and optional `styles` paths are relative
to the resource directory. All routes share this Worker. Component trees,
`$file` wrappers and declarative UI actions are rejected. Keep layout, state,
events and data access in the resource.

## Decide what is feasible

React renders into Happy DOM in an SES compartment inside a dedicated Worker.
Only filtered body mutations reach the host Shadow DOM. Check the installed
runtime before committing to a design.

| Need | Supported approach | Isolation limit |
| --- | --- | --- |
| State and interaction | Hooks, buttons, delegated click, mouse and focus handlers | Experimental text input and scoped file selection. No live layout or direct host router access |
| Lists and charts | Semantic HTML tables, lists and inline SVG shapes in JSX | No canvas, images, iframe, or custom elements |
| Navigation | User-followed anchors to registered roots, including query and fragment | Programmatic URL changes stay within the current prefix |
| Styling | CSS Modules and className, bundled stylesheet | Inline styles and style injection into the virtual head do not reach the page |
| Data | Mediated JSON POST to /graphql and /api/forms | File uploads use the host helper. No arbitrary network or direct Worker messaging |

Unsupported tags hide their entire subtree. Attributes such as id, disabled,
and style are dropped. Guard actions in handlers. Evaluate third-party
libraries by their DOM, layout, event and network requirements. Test uncertain
behavior in the running resource.

**Report limits to the resource author immediately and in the final answer.**
State the affected requirement, what you verified, the visible consequence,
a supported alternative with its trade-off, and any runtime capability needed
for full support. Ask before changing user-visible semantics. Continue independent
work. For example, “The host removed the external article link’s href.
Readers can still see the title. I can show the full address for manual
copying. Opening it directly would require a change to the host link policy.”
Never silently omit the control or weaken isolation.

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

### Resource links

For links between resources, look up the destination prefix in the active
project configuration (`resources[].prefix`). Use the public prefix, which
can differ from the resource ID. Only the host sees the registered prefix list
at runtime. For example, from `/main` with `tasktracker` registered, render

```jsx
<a href="/tasktracker?detail=DP-0FCDB&interval=7d#notes">Open task</a>
```

The user can follow this same-origin link with or without a trailing slash
on the root. Query parameters and fragments are preserved. Keep secrets out
of URLs. The host strips `href` but keeps the text for unknown roots, nested
destinations such as `/tasktracker/details`, external origins and URLs with
the reserved `resource` query parameter. Paths below the current prefix are
allowed. A link grants no additional data access.

Verify the rendered `href` in the host Shadow DOM and follow the link.
Check the destination URL including query and fragment. A Worker DOM
snapshot alone cannot confirm that the host accepted the link.

Read initial state from `window.location` at startup. Use `location` and
`history` only within the current prefix. Listen for `popstate` and
`hashchange` for browser navigation.

## Assemble and ship

1. Put this fragment directly in the resource’s `index.json`.

```json
{"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}
```

2. Keep the React source, imported UI modules, styles and built files together
   under the resource's UI directory. Mount with `createRoot(document.body).render(<App />)`
   using `createRoot` from `react-dom/client`. Render all layout and behavior in JSX.
3. Build outside the resource using the project's trusted toolchain. With
   esbuild, use a browser IIFE, bundle React and ReactDOM, automatic JSX,
   production mode, minification, CSS Modules and a text loader for imported
   GraphQL files. Rebuild JS and CSS together after source edits. Each asset
   must be UTF-8, at most 800,000 bytes, and referenced relative to the resource directory
   without escaping the resource. Omit styles if no stylesheet is emitted.
4. Use `fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)})`.
   For `/graphql`, send query and variables, check HTTP and GraphQL errors,
   and read data only from local or explicitly granted query roots. For `/api/forms`,
   send an entity or nonempty array. Each entity needs an explicit type declared
   exclusively by this resource. The host checks the entire batch and ignores
   custom headers. Keep bodies within 65,536 UTF-16 code units.
5. Run [CLI validation and deployment](publishing.md) for a standalone release, then verify the actual route inside Datapath. Inspect
   rendered nodes, styles and interactions after state changes. Verify loading,
   empty, error, save and reload behavior where applicable. Validation alone
   cannot reveal filtered elements or unsupported events. Report untested paths.
