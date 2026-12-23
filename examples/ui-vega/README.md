# Hacker News and React resources

The Hacker News resource uses a live DuckDB REST scan of the Algolia front page.
Opening the page and selecting **Обновить** each request fresh rows through GraphQL.
The table and daily chart share the last successful response in the open page.
Loaded shows when the story first appeared in its current uninterrupted series
of successful reads. The most recent arrivals appear first, with publication
time breaking ties. Returning stories count as new. Failed refreshes preserve
the order and NEW labels. Reloading the page resets this history.
The table, refresh time and chart use the browser’s local time zone. Today’s timestamps
show only hours and minutes.

Run `node examples/ui-vega/build-hacker-news.mjs` from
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
