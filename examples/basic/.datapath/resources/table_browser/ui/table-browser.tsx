import React, { useMemo, useState } from "react";
import {
  TableColumnControls, TableFilters, cycleTableSort,
  type TableFilter, type TableSort,
} from "./table-browser-controls.js";
import type { TableAction as DeclarativeAction } from "./navigation";
import {
  applyPhysicalOperations, exactCellFilter, formatCell, isCellType, matchesNativeRecord,
  usePhysicalAnchor, usePhysicalCatalog, usePhysicalColumns, usePhysicalRows, serverTextMatch, useScan,
  type PhysicalColumn, type PhysicalRow, type PhysicalTable, type ReadPhysicalRecords,
} from "./table-browser-query.js";
import { buildWideTable } from "./table-browser-wide.js";

export interface TableBrowserSearch {
  browseSort?: string;
  browseDirection?: "asc" | "desc";
  browseOrder?: string[];
  browseFilters?: string[];
  hiddenColumn?: string[];
  column?: string[];
  browsePage?: number;
  pageSize?: string;
  record?: string;
  rawRow?: string;
  filterRecord?: string;
  filterColumn?: string;
  filterValue?: string;
  pageSort?: string;
  pageDirection?: string;
  pageFilter?: string;
  pageSizeAtNavigation?: string;
  pageFilterColumn?: string;
  pageFilterValue?: string;
  layout?: "physical" | "wide";
  pivotRow?: string;
  pivotField?: string;
  pivotVersion?: string;
  pivotValue?: string;
  pivotOrder?: string[];
}

const pivotRoles = {
  row: { key: "pivotRow", label: "Row identifier" },
  field: { key: "pivotField", label: "Field name" },
  version: { key: "pivotVersion", label: "Version" },
  value: { key: "pivotValue", label: "Value" },
} as const;
const pivotRoleNames = Object.keys(pivotRoles) as (keyof typeof pivotRoles)[];
type PivotRole = keyof typeof pivotRoles;

function readPivotRoles(search: TableBrowserSearch, columns?: PhysicalColumn[]) {
  const { pivotRow: row, pivotField: field, pivotVersion: version, pivotValue: value } = search;
  if (row && field && version && value) {
    const assigned = [row, field, version, value];
    if (new Set(assigned).size === assigned.length
      && assigned.every(field => columns?.some(column => column.column_name === field))) {
      return { row, field, version, value };
    }
  }
}

function readPair(input: string): [string, string, unknown?, unknown?] | undefined {
  try {
    const pair: unknown = JSON.parse(input);
    if (Array.isArray(pair) && typeof pair[0] === "string" && typeof pair[1] === "string") {
      return [pair[0], pair[1], pair[2], pair[3]];
    }
  } catch {
    // Invalid URL state does not prevent browsing.
  }
}

function readSorts(search: TableBrowserSearch): TableSort[] {
  return search.browseOrder?.length ? search.browseOrder.flatMap(entry => {
    const [field, direction] = readPair(entry) ?? [];
    return field && (direction === "asc" || direction === "desc") ? [{ field, direction }] : [];
  }) : search.browseSort && (search.browseSort !== "row_id" || search.browseDirection === "desc")
    ? [{ field: search.browseSort, direction: search.browseDirection ?? "asc" }] : [];
}

function readFilters(search: TableBrowserSearch): TableFilter[] {
  return search.browseFilters?.length ? search.browseFilters.flatMap<TableFilter>(entry => {
    const [field, value, exact, storage] = readPair(entry) ?? [];
    if (!field || value === undefined) return [];
    if (exact === "sourceRow") return [{field, sourceRow:value, value:"Same as row "+value}];
    return [{ field, value, exact: exact === true ? true : undefined, storageType: isCellType(storage) ? storage : undefined }];
  }) : search.filterColumn && search.filterValue ? [{ field: search.filterColumn, value: search.filterValue }] : [];
}

function writeFilters(filters: TableFilter[]) {
  return filters.map(({ field, value, exact, storageType, sourceRow }) => JSON.stringify(
    sourceRow !== undefined ? [field,sourceRow,"sourceRow"] :
    storageType ? [field, value, true, storageType] : exact ? [field, value, true] : [field, value],
  ));
}

function Schema({ table, columns }: { table: PhysicalTable; columns: PhysicalColumn[] }) {
  const [open, setOpen] = useState(false);
  return <section className="tb-schema">
    <button type="button" className="tb-control" onClick={() => setOpen(!open)}>Schema</button>
    {open && <>
    <p>Row source · <code>{table.relation_type.toUpperCase()} {table.table_name}</code></p>
    {table.relation_sql && <pre><code>{table.relation_sql}</code></pre>}
    <div className="tb-grid-wrap"><table className="tb-grid">
      <thead><tr><th>Column</th><th>Declared type</th></tr></thead>
      <tbody>{columns.map(column => <tr key={column.column_name}>
        <td><code>{column.column_name}</code></td><td>{column.declared_type || "—"}</td>
      </tr>)}</tbody>
    </table></div>
  </>}
  </section>;
}

function RolePicker({id,role,choose}: {id:string; role?: PivotRole; choose:(role:PivotRole|"")=>void}) {
  const [open,setOpen] = useState(false);
  return <div>
    <button type="button" className="tb-pivot-role" aria-label={`Column role for ${id}`}
      onClick={() => setOpen(!open)}>{role ? pivotRoles[role].label : "No role"} ▾</button>
    {open && <div className="tb-options">{(["",...pivotRoleNames] as const).map(item =>
      <button key={item} type="button" className="tb-control" aria-label={item ? "Assign "+item : "Clear role"}
        onClick={() => { choose(item); setOpen(false); }}>{item ? pivotRoles[item].label : "No role"}</button>)}</div>}
  </div>;
}

// Keep large JSON and binary values out of attributes, URLs and single DOM messages.
const previewLimit = 1024;
function LongValue({value, filter}: {value:string; filter?:()=>void}) {
  const [page,setPage] = useState(-1);
  const size = 8000;
  const pages = Math.ceil(value.length / size);
  const boundary = (n:number) => {
    const index = n * size;
    const code = value.charCodeAt(index);
    return code >= 0xdc00 && code <= 0xdfff ? index - 1 : index;
  };
  return <div className="tb-long">
    {page < 0 ? <span className="tb-cell-value">{value.slice(0,200)}…</span> : <>
      <pre>{value.slice(boundary(page),boundary(page+1))}</pre>
      <span>Segment {page+1} of {pages}</span>
      {page > 0 && <button className="tb-control" onClick={() => setPage(page-1)}>Previous segment</button>}
      {page+1 < pages && <button className="tb-control" onClick={() => setPage(page+1)}>Next segment</button>}
    </>}
    <button className="tb-control" onClick={() => setPage(page < 0 ? 0 : -1)}>
      {page < 0 ? "View full value" : "Collapse value"}
    </button>
    {filter && <button className="tb-control" onClick={filter}>Filter by this value</button>}
  </div>;
}

function BrowserGrid({ rows, columns, anchor, hidden, sorts, toggleColumn, sortColumn, filterCell,
  selectRow, roleFor, assignRole }: {
  rows: PhysicalRow[]; columns: PhysicalColumn[]; anchor?: string;
  hidden: ReadonlySet<string>; sorts: TableSort[];
  toggleColumn: (id: string) => void; sortColumn: (id: string) => void;
  filterCell: (filter: TableFilter) => void; selectRow: (key: string) => void;
  roleFor: (column: string) => PivotRole | undefined;
  assignRole: (column: string, role: PivotRole | "") => void;
}) {
  const firstVisible = columns.find(column => !hidden.has(column.column_name))?.column_name;
  const headings = columns.map(({ column_name: id }) => ({
    id, collapsed: hidden.has(id),
  }));
  return <div className="tb-grid-wrap"><table className="tb-grid tb-data" data-layout="physical" aria-label="Table rows">
    <thead><tr>{headings.map(({ id, collapsed }) => {
      const primaryDirection = sorts[0]?.field === id ? sorts[0].direction : undefined;
      return <th scope="col" key={id} aria-label={id} title={id} className={collapsed ? "collapsed" : ""}
        aria-sort={primaryDirection === "asc" ? "ascending" : primaryDirection === "desc" ? "descending" : undefined}>
        <TableColumnControls label={id} columnId={id} sorts={sorts} collapsed={collapsed}
          onSort={() => sortColumn(id)} onToggleVisibility={() => toggleColumn(id)}><code>{id}</code></TableColumnControls>
        {!collapsed && <RolePicker id={id} role={roleFor(id)} choose={role => assignRole(id,role)} />}
      </th>;
    })}</tr></thead>
    <tbody>{rows.map(row => {
      const selected = row.key === anchor;
      return <tr key={row.key} aria-current={selected || undefined} className={selected ? "is-focus" : undefined}>
        {headings.map(({ id, collapsed }) => {
          if (collapsed) return <td key={id} className="collapsed" />;
          const cell = row.cells.get(id)!;
          const value = formatCell(cell);
          const long = value.length > previewLimit;
          return <td key={id} title={long ? undefined : value}>
            <div className="tb-cell-content">
              {id === firstVisible && <button type="button" className="tb-row-link"
                aria-label={`Select row ${row.key}`} title={row.key} aria-pressed={selected}
                onClick={() => selectRow(row.key)}>↗</button>}
              {long ? <LongValue value={value}
                filter={() => filterCell({field:id,sourceRow:row.key,value:"Same as row "+row.key})}/>
                : <button type="button" className={`tb-cell-value tb-filter-value${cell.cell_type === "null" ? " tb-sql-null" : ""}`}
                aria-label={`Rows with value ${value} in field ${id}`} title={value} onClick={() => filterCell(exactCellFilter(cell))}>{value}</button>}
            </div>
          </td>;
        })}
      </tr>;
    })}</tbody>
  </table></div>;
}

function WideGrid({ fields, rows, rowColumn, anchor, moveField }: {
  fields: string[]; rows: ReturnType<typeof buildWideTable>["rows"]; rowColumn: string; anchor?: string;
  moveField: (index: number, direction: -1 | 1) => void;
}) {
  return <div className="tb-grid-wrap"><table className="tb-grid tb-data" data-layout="wide" aria-label="Table rows">
    <thead><tr>
      <th scope="col" aria-label={rowColumn} title={rowColumn}><code className="tb-column-label">{rowColumn}</code></th>
      {fields.map((field, index) => {
        const label = field.length > previewLimit ? field.slice(0,200)+"…" : field || '""';
        const left = `Move column ${label} left`;
        const right = `Move column ${label} right`;
        return <th scope="col" key={field} aria-label={label} title={label}>
          <code className="tb-column-label">{label}</code>
          <div className="tb-wide-order">
            <button type="button" className="tb-control" aria-label={left} title={left}
              disabled={index === 0} onClick={() => index > 0 && moveField(index, -1)}>←</button>
            <button type="button" className="tb-control" aria-label={right} title={right}
              disabled={index === fields.length - 1} onClick={() => index + 1 < fields.length && moveField(index, 1)}>→</button>
          </div>
        </th>;
      })}
    </tr></thead>
    <tbody>{rows.map(row => {
      const selected = row.key === anchor;
      return <tr key={row.key} aria-current={selected || undefined} className={selected ? "is-focus" : undefined}>
        <th scope="row">{formatCell(row.id).length > previewLimit
          ? <LongValue value={formatCell(row.id)}/>
          : <span className="tb-cell-value" title={formatCell(row.id)}>{formatCell(row.id)}</span>}</th>
        {fields.map(field => {
          const cell = row.cells.get(field);
          const value = cell ? formatCell(cell) : undefined;
          if (value && value.length > previewLimit) return <td key={field}><LongValue value={value}/></td>;
          return <td key={field} title={value} className={cell?.cell_type === "null" ? "tb-sql-null" : undefined}>
            <span className="tb-cell-value">{value}</span>
          </td>;
        })}
      </tr>;
    })}</tbody>
  </table></div>;
}

const pageSizes = ["2", "5", "10", "25", "50", "100"];
const emptyWideFields: string[] = [];

export function openBrowserTable(route: string, table: string, resource?: string): DeclarativeAction {
  return { type: "navigate", to: { route, params: { ...(resource ? { resource } : {}), table }, search: {
    browseSort: "row_id", browseDirection: "asc", browseOrder: [], browseFilters: [], hiddenColumn: [], column: [],
    browsePage: 0, pageSize: "25", record: "", rawRow: "", filterRecord: "", filterColumn: "", filterValue: "",
    pageSort: "", pageDirection: "", pageFilter: "", pageSizeAtNavigation: "", pageFilterColumn: "", pageFilterValue: "",
    layout: "physical", pivotRow: "", pivotField: "", pivotVersion: "", pivotValue: "", pivotOrder: [],
  } } };
}

export function TableBrowserView({ table, search, read, loadRowCells, browseRoute, tableAliases, recordKeyColumns, dispatch, error, navigationResource, withCatalog }: {
  withCatalog?: boolean; navigationResource?: string; table: string; search: TableBrowserSearch; read: ReadPhysicalRecords; browseRoute: string;
  loadRowCells?: () => Promise<ReadPhysicalRecords | null>;
  tableAliases?: Record<string, string>; recordKeyColumns?: Record<string, string>;
  dispatch: (action: DeclarativeAction) => void; error?: string;
}) {
  const tableName = tableAliases && Object.hasOwn(tableAliases, table) ? tableAliases[table] ?? table : table;
  const recordKeyColumn = recordKeyColumns && Object.hasOwn(recordKeyColumns, tableName) ? recordKeyColumns[tableName] : undefined;
  const catalog = usePhysicalCatalog(read, withCatalog ? tableName : undefined);
  const object = catalog?.data?.find(candidate => candidate.table_name === tableName);
  const columnScan = usePhysicalColumns(read, object?.table_name);
  const columns = columnScan?.data;
  const roles = useMemo(() => readPivotRoles(search, columns),
    [columns, search.pivotRow, search.pivotField, search.pivotVersion, search.pivotValue]);
  const layout = search.layout === "wide" && roles ? "wide" : "physical";
  const update = (set: Partial<TableBrowserSearch>) => dispatch({ type: "updateSearch", set, history: "push" });
  const sorts = useMemo(() => readSorts(search), [search.browseOrder, search.browseSort, search.browseDirection]);
  const filters = useMemo(() => readFilters(search), [search.browseFilters, search.filterColumn, search.filterValue]);
  const pageSize = pageSizes.includes(search.pageSize ?? "") ? search.pageSize! : "25";
  const size = Number(pageSize);
  const pageContext = {
    pageSort: search.browseOrder?.length ? JSON.stringify(search.browseOrder) : search.browseSort ?? "",
    pageDirection: search.browseDirection ?? "",
    pageFilter: search.filterRecord ?? "",
    pageSizeAtNavigation: pageSize,
    pageFilterColumn: search.browseFilters?.length ? JSON.stringify(search.browseFilters) : search.filterColumn ?? "",
    pageFilterValue: search.filterValue ?? "",
  };
  const pageMatches = !search.pageSizeAtNavigation
    || (Object.keys(pageContext) as (keyof typeof pageContext)[]).every(key => pageContext[key] === search[key]);
  const explicitPage = pageMatches ? search.browsePage ?? 0 : 0;
  const anchorKey = search.rawRow || search.record;
  const anchorRecordColumn = search.rawRow ? undefined : recordKeyColumn;
  const recordFilter = search.filterRecord ?? "";
  const scanAll = layout === "wide" || Boolean(sorts.length || filters.length || recordFilter);
  const lookup = !scanAll && (!explicitPage || !search.rawRow) ? anchorKey : undefined;
  const located = usePhysicalAnchor(read, object, lookup, anchorRecordColumn);
  const textMatch = loadRowCells && serverTextMatch(filters, layout === "wide" ? roles?.row : undefined);
  const support = useScan(read, "row_cells", () => loadRowCells!(), Boolean(textMatch && columns));
  // Undefined means discovery is pending or failed. Only a confirmed absence allows a flat scan.
  const ready = !textMatch || support?.data !== undefined;
  const matchingRows = textMatch && support?.data ? { ...textMatch, read: support.data } : undefined;
  const allRows = usePhysicalRows(read, scanAll && ready ? object : undefined, columns, 0, undefined, matchingRows);
  const ordered = useMemo(() => allRows?.data && applyPhysicalOperations(allRows.data, sorts, filters, recordFilter, recordKeyColumn),
    [allRows?.data, sorts, filters, recordFilter, recordKeyColumn]);
  const wide = useMemo(
    () => layout === "wide" && ordered && roles ? buildWideTable(ordered, roles, search.pivotOrder ?? emptyWideFields) : undefined,
    [layout, ordered, roles, search.pivotOrder],
  );
  let anchorIndex = located?.data?.index ?? -1;
  if (anchorKey && ordered) {
    anchorIndex = ordered.findIndex(row => row.key === anchorKey);
    if (anchorIndex === -1 && anchorRecordColumn) {
      anchorIndex = ordered.findIndex(row => matchesNativeRecord(row, anchorKey, anchorRecordColumn));
    }
  }
  const physicalAnchor = ordered?.[anchorIndex];
  if (wide && roles && physicalAnchor) {
    const id = physicalAnchor.cells.get(roles.row);
    anchorIndex = wide.rows.findIndex(row => row.id.cell_type === id?.cell_type && row.id.cell_value === id.cell_value);
  }
  const total = layout === "wide" ? wide?.rows.length : scanAll ? ordered?.length : object?.row_count;
  const lastPage = Math.max(1, Math.ceil((total ?? 0) / size));
  const page = explicitPage ? Math.min(lastPage, explicitPage) : 1 + Math.floor(Math.max(0, anchorIndex) / size);
  const start = (page - 1) * size;
  const count = total === undefined ? undefined : Math.min(size, total - start);
  const locating = Boolean(lookup && located?.data === undefined && !located?.error && !explicitPage);
  const pageRows = usePhysicalRows(read, scanAll || locating ? undefined : object, columns, start, count);
  const rows = scanAll ? ordered?.slice(start, start + size) : pageRows?.data;
  const wideRows = wide?.rows.slice(start, start + size);
  const visibleCount = layout === "wide" ? wideRows?.length : rows?.length;
  const anchor = physicalAnchor?.key ?? located?.data?.key ?? anchorKey;
  const hidden = new Set(search.hiddenColumn);
  const selectedColumns = search.column;
  if (selectedColumns?.length && columns) {
    // Older table switches wrote the empty array as a single string in the URL.
    const legacyReset = selectedColumns.length === 1 && selectedColumns[0] === "[]"
      && !columns.some(column => column.column_name === "[]");
    if (!legacyReset) {
      for (const column of columns) {
        if (!selectedColumns.includes(column.column_name)) hidden.add(column.column_name);
      }
    }
  }
  function toggleColumn(id: string) {
    if (hidden.has(id)) hidden.delete(id);
    else hidden.add(id);
    update({ column: [], hiddenColumn: [...hidden] });
  }
  function sortColumn(id: string) {
    update({ browseSort: "row_id", browseDirection: "asc", browsePage: 0,
      browseOrder: cycleTableSort(sorts, id).map(({ field, direction }) => JSON.stringify([field, direction])) });
  }
  function applyFilters(next: TableFilter[]) {
    update({ filterRecord: "", filterColumn: "", filterValue: "", browseFilters: writeFilters(next), browsePage: 0 });
  }
  function filterCell(filter: TableFilter) {
    update({ filterColumn: "", filterValue: "", rawRow: "", record: "", browsePage: 0,
      browseFilters: writeFilters([...filters.filter(current => current.field !== filter.field), filter]) });
  }
  function assignRole(column: string, role: PivotRole | "") {
    const set: Partial<TableBrowserSearch> = { layout: "physical", browsePage: 0 };
    for (const name of pivotRoleNames) {
      const { key } = pivotRoles[name];
      if (name === role) set[key] = column;
      else if (search[key] === column) set[key] = "";
    }
    if (set.pivotField !== undefined && set.pivotField !== search.pivotField) set.pivotOrder = [];
    update(set);
  }
  function moveField(index: number, direction: -1 | 1) {
    if (!wide) return;
    const fields = [...wide.fields];
    const next = index + direction;
    const field = fields[index];
    const neighbor = fields[next];
    if (field === undefined || neighbor === undefined) return;
    fields[index] = neighbor;
    fields[next] = field;
    const visibleFields = new Set(wide.fields);
    update({ pivotOrder: [...fields, ...(search.pivotOrder ?? []).filter(field => !visibleFields.has(field))] });
  }
  const rowError = support?.error ?? allRows?.error ?? pageRows?.error;
  const errors = [...new Set([error, catalog?.error, columnScan?.error, located?.error, rowError].filter(Boolean))];

  return <section className="dp-table-browser" lang="en" aria-label="Table browser">
    <div className="tb-workspace">
      {(catalog?.data?.length ?? 0) > 1 && <nav className="tb-table-nav" aria-label="Tables">
        {catalog?.data?.map(({ table_name, relation_type }) => {
          const selected = table_name === tableName;
          return <button key={table_name} className="tb-table-tab" type="button" aria-current={selected ? "page" : undefined}
            onClick={() => { if (!selected) dispatch(openBrowserTable(browseRoute, table_name, navigationResource)); }}>
            <span className="tb-nav-copy"><strong>{table_name}</strong></span>
            <span className="tb-kind" data-object-type={relation_type}>{relation_type.toUpperCase()}</span>
          </button>;
        })}
      </nav>}
      <header className="tb-heading"><div className="tb-title-line"><h1>{tableName}</h1>
        {object && <span className="tb-kind" data-object-type={object.relation_type}>{object.relation_type.toUpperCase()}</span>}
      </div></header>
      {errors.map(message => <p key={message} role="alert">{message}</p>)}
      {!catalog?.data && !catalog?.error && <p role="status">Loading catalog…</p>}
      {catalog?.data && !object && <p>Table was not found in the catalog.</p>}
      {object && !columns && !columnScan?.error && <p role="status">Loading schema…</p>}
      {object && columns && <section className="tb-browser-panel" aria-label="Table data">
        <div className="tb-toolbar">
          {roles && <div className="tb-layout-toggle" role="group" aria-label="Table layout">
            <button type="button" className={layout === "physical" ? "tb-control active" : "tb-control"}
              onClick={() => { if (layout !== "physical") update({ layout: "physical", browsePage: 0 }); }}>Physical</button>
            <button type="button" className={layout === "wide" ? "tb-control active" : "tb-control"}
              onClick={() => { if (layout !== "wide") update({ layout: "wide", browsePage: 0 }); }}>Wide</button>
          </div>}
          <div className="tb-layout-toggle" role="group" aria-label="Rows per page">
            <span>Rows per page</span>
            {pageSizes.map(option => <button key={option} type="button"
              className={pageSize === option ? "tb-control active" : "tb-control"}
              onClick={() => update({pageSize:option,browsePage:0})}>{option}</button>)}
          </div>
          <TableFilters columns={columns.map(({ column_name }) => ({ field: column_name, label: column_name }))}
            filters={filters} onApply={applyFilters} />
          {recordFilter && <button className="tb-control" type="button" onClick={() => update({ filterRecord: "", browsePage: 0 })}>
            Clear row key filter
          </button>}
        </div>
        {visibleCount === undefined && !rowError && <p role="status">Loading rows…</p>}
        {visibleCount === 0 && <div className="tb-empty"><p>No rows match the selected options.</p></div>}
        {layout === "wide" && roles
          ? <WideGrid fields={wide?.fields ?? []} rows={wideRows ?? []} rowColumn={roles.row}
              anchor={wide?.rows[anchorIndex]?.key} moveField={moveField} />
          : <BrowserGrid rows={rows ?? []} columns={columns} anchor={anchor} hidden={hidden}
              sorts={sorts} sortColumn={sortColumn} toggleColumn={toggleColumn}
              roleFor={column => pivotRoleNames.find(role => search[pivotRoles[role].key] === column)} assignRole={assignRole}
              filterCell={filterCell} selectRow={key => update({ ...pageContext, rawRow: key, record: "", browsePage: page })} />}
        {Boolean(visibleCount) && <footer className="tb-pager-bar">
          <span>Rows {start + 1}–{start + visibleCount!}</span>
          <div className="tb-pager-controls" role="group" aria-label="Pagination">
            <button type="button" className="tb-control" aria-label="Previous page" disabled={page <= 1}
              onClick={() => page > 1 && update({ ...pageContext, browsePage: page - 1 })}>‹</button>
            <span>Page {page}</span>
            <button type="button" className="tb-control" aria-label="Next page" disabled={page >= lastPage}
              onClick={() => page < lastPage && update({ ...pageContext, browsePage: page + 1 })}>›</button>
          </div>
        </footer>}
        {anchorKey && anchorIndex < 0 && (ordered || located?.data === null) && <div className="tb-hidden-focus">
          <p>The selected row is missing or hidden by a filter.</p>
        </div>}
        {anchorKey && <div className="tb-anchor"><span>Selected row <code>{anchorKey}</code></span></div>}
        <Schema table={object} columns={columns} />
      </section>}
    </div>
  </section>;
}
