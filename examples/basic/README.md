# Basic project

The project contains the catalog, task tracker, Hacker News, file uploader,
Personal Budget, Table Browser, Codex sessions, React demo, tic-tac-toe and
to-do list. All ten resources live under `.datapath/resources`. The project
ID remains stable to preserve storage and connector state.

## Hacker News

The Hacker News resource uses a live DuckDB REST scan of the Algolia front page.
Open `/hacker-news`, select **Connect algolia** and verify the suggested
domain. **Preview request** stays local. **Allow one request** sends a real
test. Review the response and tick the permission checkbox before choosing
**Activate**. Use **Revoke algolia** to disable future requests.
The host stores the permission separately from the DuckDB file.

Hacker News owns the `dp_hacker_news` schema in the shared project DuckDB file. **Mark as read** and **✓ Read**
append a read or unread event through the Form API. The SQL view joins the
current feed with the latest decision for each story ID. All readers of the
resource share these marks, including after reload. Only the marks persist.
The Worker serializes marks for different stories. Repeated clicks on a
pending story are ignored until the authoritative projection returns.
The queue lives in the open page. Wait for confirmation before leaving.
Opening the page and selecting **Refresh** each request fresh rows through GraphQL.
The table and daily chart share the last successful response in the open page.
Loaded shows when the story first appeared in its current uninterrupted series
of successful reads. The most recent arrivals appear first, with publication
time breaking ties. Returning stories count as new. Failed refreshes preserve
the order and NEW labels. Reloading the page resets this history.
The table, refresh time and chart use the browser’s local time zone. Today’s timestamps
show only hours and minutes.

Run `node examples/basic/build-hacker-news.mjs` from
the checkout root after editing the JSX, CSS or query documents.

The default resource at `/main` uses a static list in
`.datapath/resources/main/ui/app.jsx` inside this example. Update it when paths change.
The host permits links to registered resource roots. Open
`/tasktracker` directly for the project journal or `/hacker-news` for Hacker News.
Run `node examples/basic/build-tracker.mjs` from the checkout root to rebuild
the catalog and tracker.

Start the data runtime from the repository root:

```sh
datapath start --instance local --project examples/basic/.datapath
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
`node examples/basic/build-resource-ui.mjs` from the checkout root to
rebuild Personal Budget, Table Browser, Uploader and the CLI starter template.
Personal Budget links to the registered Uploader root with a native anchor.
