import React, { useMemo } from "react";
import type { Provider as BrowserProvider } from "./browser";
import { useCatalogLevel, type ReadPhysicalRecords } from "./table-browser-query.js";

export interface CatalogActions {
  expanded: ReadonlySet<string>;
  selected?: { resource?: string; table?: string };
  toggle: (path: readonly string[]) => void;
  openTable: (resource: string, table: string) => void;
}

type CatalogReader = (provider: BrowserProvider) => ReadPhysicalRecords;

export function CatalogResource({ provider, createReader, actions }: {
  provider: BrowserProvider; createReader: CatalogReader; actions: CatalogActions;
}) {
  const read = useMemo(() => createReader(provider), [provider, createReader]);
  const path = [provider.id];
  const open = actions.expanded.has(JSON.stringify(path));
  return <li>
    <button type="button" className="tb-catalog-resource" aria-expanded={open} onClick={() => actions.toggle(path)}>
      <span aria-hidden="true">{open ? "▾" : "▸"}</span> {provider.label ?? provider.id}
    </button>
    {open && <CatalogLevel path={path} hierarchical={provider.catalogHasParent} read={read} actions={actions} />}
  </li>;
}

function CatalogLevel({ path, hierarchical, read, actions }: {
  path: string[]; hierarchical: boolean; read: ReadPhysicalRecords; actions: CatalogActions;
}) {
  const resource = path[0]!;
  const parent = hierarchical ? (path.length === 1 ? "" : path.at(-1)) : undefined;
  const level = useCatalogLevel(read, parent);
  if (!level) return <p role="status">Loading tables…</p>;
  if (level.error) return <p role="alert">{level.error}</p>;
  if (!level.data?.length) return <p>{path.length === 1 ? "No tables are published." : "No child tables."}</p>;
  return <ul>
    {level.data.map(({ table_name, relation_type }) => {
      const childPath = [...path, table_name];
      const open = hierarchical && actions.expanded.has(JSON.stringify(childPath));
      const selected = actions.selected?.resource === resource && actions.selected?.table === table_name;
      return <li key={table_name}>
        <div className="tb-catalog-row">
          {hierarchical && <button type="button" className="tb-catalog-toggle" aria-expanded={open}
            aria-label={`${open ? "Collapse" : "Expand"} ${table_name}`} onClick={() => actions.toggle(childPath)}>
            <span aria-hidden="true">{open ? "▾" : "▸"}</span>
          </button>}
          <button type="button" className={selected ? "tb-catalog-link active" : "tb-catalog-link"} aria-current={selected ? "page" : undefined}
            onClick={() => { if (!selected) actions.openTable(resource, table_name); }}>{table_name}</button>
          <span className="tb-catalog-type">{relation_type}</span>
        </div>
        {open && <CatalogLevel path={childPath} hierarchical read={read} actions={actions} />}
      </li>;
    })}
  </ul>;
}
