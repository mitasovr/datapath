# React resource UI

Use this path for all new resource UI, including simple pages. Leave existing
declarative screens working. When a requested change would require migrating
an existing screen, explain the impact and agree on scope before replacing it.
Never add legacy widgets or a second execution mode to bypass a missing feature.

## Decide what is feasible

React renders into Happy DOM in an SES compartment inside a dedicated Worker.
Only filtered body mutations reach the host Shadow DOM. Check the installed
runtime before committing to a design.

| Need | Supported approach | Isolation limit |
| --- | --- | --- |
| State and interaction | Hooks, buttons, delegated click, mouse and focus handlers | No input, keyboard, pointer or wheel bridge, live layout or host router access |
| Lists and charts | Semantic HTML tables, lists and inline SVG shapes in JSX | No canvas, images, iframe, custom elements or navigation links |
| Styling | CSS Modules and className, bundled stylesheet | Inline styles and style injection into the virtual head do not reach the page |
| Data | Mediated JSON POST to /graphql and /api/forms | No arbitrary network, file picker, multipart or direct Worker messaging |

Unsupported tags hide their entire subtree. Attributes such as id, disabled,
style and href are dropped. Guard actions in handlers. Evaluate third-party
libraries by their DOM, layout, event and network requirements. Test uncertain
behavior in the running resource.

**Report limits to the resource author immediately and in the final answer.**
State the affected requirement, what you verified, the visible consequence,
a supported alternative with its trade-off, and any runtime capability needed
for full support. Ask before changing user-visible semantics. Continue independent
work. For example, “The requested free-text filter cannot accept typing because
the host removes inputs and forwards no input events. I can offer fixed category
buttons, which would lose free-text search. Full search needs input support in
the host and event bridge.” Never silently omit the control or weaken isolation.

## Assemble and ship

1. Register the interface in the resource index and select it through its
   entrypoint or route. For example, use `{"id":"app","file":"ui/app.json"}`
   in `interfaces`. Use only the worker mount in the interface file.

```json
{
  "root": "app",
  "elements": {
    "app": {
      "type": "ResourceWorker",
      "props": {
        "script": {"$file": "bundle.js"},
        "styles": {"$file": "bundle.css"}
      },
      "children": []
    }
  }
}
```

2. Keep the React source, imported UI modules, styles and built files together
   under the resource's UI directory. Mount with `createRoot(document.body).render(<App />)`
   using `createRoot` from `react-dom/client`. Render all layout and behavior in JSX.
3. Build outside the resource using the project's trusted toolchain. With
   esbuild, use a browser IIFE, bundle React and ReactDOM, automatic JSX,
   production mode, minification, CSS Modules and a text loader for imported
   GraphQL files. Rebuild JS and CSS together after source edits. Each asset
   must be UTF-8, at most 800,000 bytes, and referenced relative to the interface
   without escaping the resource. Omit styles if no stylesheet is emitted.
4. Use `fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)})`.
   For `/graphql`, send query and variables, check HTTP and GraphQL errors,
   and use only queries rooted in the resource's own subgraph. For `/api/forms`,
   send an entity or nonempty array. Each entity needs an explicit type declared
   exclusively by this resource. The host checks the entire batch and ignores
   custom headers. Keep bodies within 65,536 UTF-16 code units.
5. Validate the project, then verify the actual route inside Datapath. Inspect
   rendered nodes, styles and interactions after state changes. Verify loading,
   empty, error, save and reload behavior where applicable. Validation alone
   cannot reveal filtered elements or unsupported events. Report untested paths.
