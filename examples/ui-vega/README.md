# Hacker News and React resources

Open `/hacker-news` for the Hacker News daily chart and ten most recent stories.
The `dashboard` resource keeps its original GraphQL namespace. The React
interface imports the daily and recent queries from the resource and draws
the chart with SVG. Click a story domain to reveal its URL for copying. Run `node examples/ui-vega/build-hacker-news.mjs` from
the checkout root after editing the JSX, CSS or query documents.

The default resource at `/main` uses a static list in
`.datapath/resources/main/ui/app.jsx` at the repository root. Update it when paths change.
The host strips destinations outside the current resource prefix. Open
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

The inventory example publishes an independent stable contract from a CSV
upload. On an instance serving this project, upload the synthetic fixture:

```sh
curl -fsS -F type=inventory_import \
  -F 'items=@examples/ui-vega/fixtures/inventory.csv;type=text/csv' \
  http://127.0.0.1:3281/api/forms
```

Query `inventory__stock__inventory_items { sku label quantity }` at
`/graphql`. Uploading the same file twice keeps the same published rows.
