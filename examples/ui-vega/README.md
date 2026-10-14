# UI and Vega example

A minimal resource without data sources or GraphQL. It demonstrates:

- a json-render interface with a two-level navigation tree in the left column;
- a main column that occupies all remaining width;
- a platform visualization declaration;
- a Vega-Lite specification with local demonstration data.

Run from the frontend workspace:

```sh
cd runtime/frontend
pnpm install
pnpm dev
```

Run another resource with `DATAPATH_RESOURCE=/absolute/path/to/resource pnpm dev`.
