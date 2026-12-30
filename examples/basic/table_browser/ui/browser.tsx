import React, { useEffect, useMemo, useState } from "react";
import { CatalogResource, type CatalogActions } from "./table-browser-catalog";
import { TableBrowserView, openBrowserTable } from "./table-browser";
import { nextUrl, readRoute, type TableAction } from "./navigation";
import { cellFields } from "./providers";
import type { ReadPhysicalRecords } from "./table-browser-query";

export interface Provider {
  id: string;
  label?: string;
  document: string;
  catalogDocument: string;
  catalogHasParent: boolean;
  rowCells?: {document: string; type: string};
}

async function queryData(query: string, variables: Record<string, unknown>) {
  const response = await fetch("/graphql", {method:"POST", body:JSON.stringify({query,variables})});
  const result = await response.json();
  if (response.status !== 200 || result.errors?.length || !result.data) {
    throw new Error(result.errors?.[0]?.message ?? "Could not load table data");
  }
  return result.data;
}

function reader(query: string): ReadPhysicalRecords {
  return async (variables, signal) => {
    signal.throwIfAborted();
    const {records} = await queryData(query, variables);
    if (!Array.isArray(records)) throw new Error("Could not load table records");
    return records;
  };
}

const typeQuery = `query BrowseType($name: String!) {
  __type(name: $name) { fields(includeDeprecated: true) { name } }
}`;

function rowCellsLoader({type, document}: NonNullable<Provider["rowCells"]>) {
  let cached: ReadPhysicalRecords | null | undefined;
  return async () => {
    if (cached !== undefined) return cached;
    const {__type} = await queryData(typeQuery, {name: type});
    const fields = __type?.fields;
    const names = new Set(Array.isArray(fields) ? fields.map(field => field?.name) : []);
    if (!cellFields.every(name => names.has(name))
        || [...names].some(name => typeof name !== "string" || !name)) {
      throw new Error("Could not inspect the table model");
    }
    cached = names.has("row_cells") ? reader(document) : null;
    return cached;
  };
}

const catalogReader = (provider: Provider) => reader(provider.catalogDocument);

declare const window: Window & {readonly resourcePath: string};

export function useTableRoute() {
  const snapshot = () => readRoute(new URL(window.location.href), window.resourcePath);
  const [route, setRoute] = useState(snapshot);
  useEffect(() => {
    const refresh = () => setRoute(snapshot());
    window.addEventListener("popstate", refresh);
    return () => window.removeEventListener("popstate", refresh);
  }, []);
  function dispatch(action: TableAction) {
    const url = nextUrl(new URL(window.location.href), window.resourcePath, action);
    window.history.pushState(null, "", url.href);
    setRoute(snapshot());
  }
  return {...route, dispatch};
}

export function Browser({providers}: {providers: Provider[]}) {
  const {search, path, resource, table, dispatch} = useTableRoute();
  const provider = providers.find(p => p.id === resource);
  const read = useMemo(() => provider && reader(provider.document), [provider]);
  const loadRowCells = useMemo(() => provider?.rowCells && rowCellsLoader(provider.rowCells), [provider]);
  if (!table && path !== "/") return <p role="alert">Route not found: {path}</p>;
  const expanded = new Set<string>(search.browseOpen);
  const actions: CatalogActions = {
    expanded,
    selected: resource && table ? {resource,table} : undefined,
    toggle(path) {
      const key = JSON.stringify(path);
      const descendants = key.slice(0,-1) + ",";
      const browseOpen = expanded.has(key)
        ? [...expanded].filter(item => item !== key && !item.startsWith(descendants))
        : [...expanded,key];
      dispatch({type:"updateSearch",set:{browseOpen}});
    },
    openTable: (id,name) => dispatch(openBrowserTable(name,id)),
  };
  return <main className="tables">
    <nav className="tb-catalog" aria-label="Table catalog">
      <h2>Table catalog</h2>
      {providers.length ? <ul>{providers.map(p => <CatalogResource key={p.id} provider={p}
        createReader={catalogReader} actions={actions} />)}</ul> : <p>No tables are published.</p>}
    </nav>
    {table && (read ? <TableBrowserView key={JSON.stringify([resource,table])} table={table} search={search}
      read={read} loadRowCells={loadRowCells} dispatch={dispatch} withCatalog />
      : <p role="alert">Source {resource} is not available.</p>)}
  </main>;
}
