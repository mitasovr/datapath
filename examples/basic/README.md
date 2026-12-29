# Basic resource examples

The examples include the catalog, task tracker, Hacker News, file uploader,
Personal Budget, Table Browser, Codex sessions, React demo, tic-tac-toe and
to-do list. All ten resources live under `.datapath/resources`. Select one root per instance. Each root brings its declared dependencies.

## Hacker News

The Hacker News resource uses a live DuckDB REST scan of the Algolia front page.
Open the gateway root, select **Connect algolia** and verify the suggested
domain. **Preview request** stays local. **Allow one request** sends a real
test. Review the response and tick the permission checkbox before choosing
**Activate**. Use **Revoke algolia** to disable future requests.
The host stores the permission separately from the DuckDB file.

Hacker News owns the `dp_hacker_news` schema in the application DuckDB file. **Mark as read** and **✓ Read**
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

## Launch

See the [CLI guide](../../runtime/cli/README.md) for a Hacker News example.
The [lifecycle guide](../../docs/09-source-lifecycle.md) lists the separate
Codex and tracker commands. The [graph guide](../../docs/resource-graph.md)
shows how to launch the budget and its uploader from a versioned store.

The static links in `main` do not register applications or grant access.
Run `node examples/basic/build-tracker.mjs` to rebuild the catalog and tracker.

## React interfaces

Each resource declares its UI in `index.json`,
for example `{"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}`. Run
`node examples/basic/build-resource-ui.mjs` from the checkout root to
rebuild Personal Budget, Table Browser, Uploader and the CLI starter template.
Personal Budget links to the registered Uploader root with a native anchor.
