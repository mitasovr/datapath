# Hacker News and React resources

Open `/hacker-news` for the Hacker News daily chart and ten most recent stories.
The `dashboard` resource keeps its original GraphQL namespace. The React
interface imports the daily and recent queries from the resource and draws
the chart with SVG. Click a story domain to reveal its URL for copying. Run `node examples/ui-vega/build-hacker-news.mjs` from
the checkout root after editing the JSX, CSS or query documents.

The default resource at `/main` uses a static list in
`.datapath/resources/main/ui/app.jsx` at the repository root. Update it when paths change.
The host permits links to registered resource roots. Open
`/tasktracker` directly for the project journal or `/hacker-news` for Hacker News.
Run `node examples/ui-vega/build-tracker.mjs` from the checkout root to rebuild
the catalog and tracker.

Start the data runtime from the repository root:

```sh
python3 runtime/data/scripts/manage.py start
```

Then run the frontend workspace:

```sh
cd runtime/frontend
pnpm install
pnpm dev
```

Run another resource with `DATAPATH_RESOURCE=/absolute/path/to/resource pnpm dev`.

To compile the data declarations without starting containers:

```sh
python3 runtime/data/scripts/manage.py compile
```

## React interfaces

Each resource declares its UI in `index.json`,
for example `{"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}`. Run
`node examples/ui-vega/build-resource-ui.mjs` from the checkout root to
rebuild Personal Budget, Table Browser, Uploader and the CLI starter template.
Personal Budget links to the registered Uploader root with a native anchor.
