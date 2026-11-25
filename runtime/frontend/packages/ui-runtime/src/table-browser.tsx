import React, { useMemo, useRef, useState } from "react";
import {
  TableColumnControls, TableFilters, collapsedColumnWidth, cycleTableSort,
  type TableFilter, type TableSort,
} from "./table-browser-controls.js";
import type { DeclarativeAction } from "./actions.js";
import {
  applyPhysicalOperations, exactCellFilter, formatCell, isCellType, matchesNativeRecord,
  usePhysicalAnchor, usePhysicalCatalog, usePhysicalColumns, usePhysicalRows,
  type PhysicalColumn, type PhysicalRow, type PhysicalTable, type ReadPhysicalRecords,
} from "./table-browser-query.js";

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
  return search.browseFilters?.length ? search.browseFilters.flatMap(entry => {
    const [field, value, exact, storage] = readPair(entry) ?? [];
    if (!field || value === undefined) return [];
    return [{ field, value, exact: exact === true ? true : undefined, storageType: isCellType(storage) ? storage : undefined }];
  }) : search.filterColumn && search.filterValue ? [{ field: search.filterColumn, value: search.filterValue }] : [];
}

function writeFilters(filters: TableFilter[]) {
  return filters.map(({ field, value, exact, storageType }) => JSON.stringify(
    storageType ? [field, value, true, storageType] : exact ? [field, value, true] : [field, value],
  ));
}

function Schema({ table, columns }: { table: PhysicalTable; columns: PhysicalColumn[] }) {
  return <details className="tb-schema">
    <summary>Схема</summary>
    <p>Источник строк · <code>{table.relation_type.toUpperCase()} {table.table_name}</code></p>
    {table.relation_sql && <pre><code>{table.relation_sql}</code></pre>}
    <div className="tb-grid-wrap"><table className="tb-grid">
      <thead><tr><th>Колонка</th><th>Объявленный тип</th></tr></thead>
      <tbody>{columns.map(column => <tr key={column.column_name}>
        <td><code>{column.column_name}</code></td><td>{column.declared_type || "—"}</td>
      </tr>)}</tbody>
    </table></div>
  </details>;
}

const minColumnWidth = 72;
const maxColumnWidth = 1200;

function ResizeHandle({ label, width, onResize }: { label: string; width: number; onResize: (width: number) => void }) {
  const drag = useRef<{ pointerId: number; x: number; width: number } | null>(null);
  return <span className="tb-resize-handle" role="separator" aria-orientation="vertical" tabIndex={0}
    aria-label={`Ширина колонки ${label}`} aria-valuemin={minColumnWidth} aria-valuemax={maxColumnWidth}
    aria-valuenow={width} aria-valuetext={`${width} px`}
    onPointerDown={event => {
      if (event.button !== 0 || drag.current) return;
      event.preventDefault();
      event.currentTarget.focus({ preventScroll: true });
      event.currentTarget.setPointerCapture?.(event.pointerId);
      drag.current = { pointerId: event.pointerId, x: event.clientX, width };
    }}
    onPointerMove={event => {
      if (drag.current?.pointerId !== event.pointerId) return;
      onResize(drag.current.width + event.clientX - drag.current.x);
    }}
    onPointerUp={event => {
      if (drag.current?.pointerId !== event.pointerId) return;
      onResize(drag.current.width + event.clientX - drag.current.x);
      drag.current = null;
    }}
    onLostPointerCapture={event => {
      if (drag.current?.pointerId === event.pointerId) drag.current = null;
    }}
    onPointerCancel={event => {
      if (drag.current?.pointerId === event.pointerId) drag.current = null;
    }}
    onKeyDown={event => {
      const step = event.shiftKey ? 48 : 16;
      switch (event.key) {
        case "ArrowLeft": onResize(width - step); break;
        case "ArrowRight": onResize(width + step); break;
        case "Home": onResize(minColumnWidth); break;
        case "End": onResize(maxColumnWidth); break;
        default: return;
      }
      event.preventDefault();
    }} />;
}

function BrowserGrid({ rows, columns, anchor, hidden, widths, sorts, toggleColumn, sortColumn, resizeColumn, filterCell, selectRow }: {
  rows: PhysicalRow[]; columns: PhysicalColumn[]; anchor?: string;
  hidden: ReadonlySet<string>; widths?: ReadonlyMap<string, number>; sorts: TableSort[];
  toggleColumn: (id: string) => void; sortColumn: (id: string) => void; resizeColumn: (id: string, width: number) => void;
  filterCell: (filter: TableFilter) => void; selectRow: (key: string) => void;
}) {
  const firstVisible = columns.find(column => !hidden.has(column.column_name))?.column_name;
  const headings = columns.map(({ column_name: id }) => ({
    id, collapsed: hidden.has(id),
    width: hidden.has(id) ? collapsedColumnWidth : widths?.get(id) ?? 160,
  }));
  return <div className="tb-grid-wrap"><table className="tb-grid" data-layout="physical"
    style={{ width: headings.reduce((total, heading) => total + heading.width, 0) }} aria-label="Строки таблицы">
    <colgroup>{headings.map(({ id, width }) => <col key={id} style={{ width }} />)}</colgroup>
    <thead><tr>{headings.map(({ id, width, collapsed }) => {
      const primaryDirection = sorts[0]?.field === id ? sorts[0].direction : undefined;
      return <th scope="col" key={id} aria-label={id} title={id} data-collapsed={collapsed || undefined}
        aria-sort={primaryDirection === "asc" ? "ascending" : primaryDirection === "desc" ? "descending" : undefined}>
        <TableColumnControls label={id} columnId={id} sorts={sorts} collapsed={collapsed}
          onSort={() => sortColumn(id)} onToggleVisibility={() => toggleColumn(id)}><code>{id}</code></TableColumnControls>
        {!collapsed && <ResizeHandle label={id} width={width} onResize={next => resizeColumn(id, next)} />}
      </th>;
    })}</tr></thead>
    <tbody>{rows.map(row => {
      const selected = row.key === anchor;
      return <tr key={row.key} aria-current={selected || undefined} className={selected ? "is-focus" : undefined}>
        {headings.map(({ id, collapsed }) => {
          if (collapsed) return <td key={id} data-collapsed />;
          const cell = row.cells.get(id)!;
          const value = formatCell(cell);
          const filterLabel = `Строки со значением ${value} в поле ${id}`;
          return <td key={id} title={value}>
            <div className="tb-cell-content">
              {id === firstVisible && <button type="button" className="tb-row-link"
                aria-label={`Выбрать строку ${row.key}`} title={row.key} aria-pressed={selected}
                onClick={() => selectRow(row.key)}>↗</button>}
              <button type="button" className={`tb-cell-value tb-filter-value${cell.cell_type === "null" ? " tb-sql-null" : ""}`}
                aria-label={filterLabel} title={value} onClick={() => filterCell(exactCellFilter(cell))}>{value}</button>
            </div>
          </td>;
        })}
      </tr>;
    })}</tbody>
  </table></div>;
}

const pageSizes = ["2", "5", "10", "25", "50", "100"];

export function TableBrowserView({ table, search, read, browseRoute, tableAliases, recordKeyColumns, dispatch, error }: {
  table: string; search: TableBrowserSearch; read: ReadPhysicalRecords; browseRoute: string;
  tableAliases?: Record<string, string>; recordKeyColumns?: Record<string, string>;
  dispatch: (action: DeclarativeAction) => void; error?: string;
}) {
  const tableName = tableAliases && Object.hasOwn(tableAliases, table) ? tableAliases[table] ?? table : table;
  const recordKeyColumn = recordKeyColumns && Object.hasOwn(recordKeyColumns, tableName) ? recordKeyColumns[tableName] : undefined;
  const catalog = usePhysicalCatalog(read);
  const object = catalog?.data?.find(candidate => candidate.table_name === tableName);
  const columnScan = usePhysicalColumns(read, object?.table_name);
  const columns = columnScan?.data;
  const update = (set: Partial<TableBrowserSearch>) => dispatch({ type: "updateSearch", set, history: "push" });
  const [widths, setWidths] = useState(new Map<string, ReadonlyMap<string, number>>());
  function resizeColumn(column: string, width: number) {
    const next = Math.max(minColumnWidth, Math.min(maxColumnWidth, Math.round(width)));
    setWidths(current => new Map(current).set(tableName, new Map(current.get(tableName)).set(column, next)));
  }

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
  const scanAll = Boolean(sorts.length || filters.length || recordFilter);
  const lookup = !scanAll && (!explicitPage || !search.rawRow) ? anchorKey : undefined;
  const located = usePhysicalAnchor(read, object, lookup, anchorRecordColumn);
  const allRows = usePhysicalRows(read, scanAll ? object : undefined, columns, 0);
  const ordered = useMemo(() => allRows?.data && applyPhysicalOperations(allRows.data, sorts, filters, recordFilter, recordKeyColumn),
    [allRows?.data, sorts, filters, recordFilter, recordKeyColumn]);
  let anchorIndex = located?.data?.index ?? -1;
  if (anchorKey && ordered) {
    anchorIndex = ordered.findIndex(row => row.key === anchorKey);
    if (anchorIndex === -1 && anchorRecordColumn) {
      anchorIndex = ordered.findIndex(row => matchesNativeRecord(row, anchorKey, anchorRecordColumn));
    }
  }
  const total = scanAll ? ordered?.length : object?.row_count;
  const lastPage = Math.max(1, Math.ceil((total ?? 0) / size));
  const page = explicitPage ? Math.min(lastPage, explicitPage) : 1 + Math.floor(Math.max(0, anchorIndex) / size);
  const start = (page - 1) * size;
  const count = total === undefined ? undefined : Math.min(size, total - start);
  const locating = Boolean(lookup && located?.data === undefined && !located?.error && !explicitPage);
  const pageRows = usePhysicalRows(read, scanAll || locating ? undefined : object, columns, start, count);
  const rows = scanAll ? ordered?.slice(start, start + size) : pageRows?.data;
  const anchor = ordered?.[anchorIndex]?.key ?? located?.data?.key ?? anchorKey;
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
  function navigateTable(next: string) {
    dispatch({ type: "navigate", to: { route: browseRoute, params: { table: next }, search: {
      browseSort: "row_id", browseDirection: "asc", browseOrder: [], browseFilters: [], hiddenColumn: [], column: [],
      browsePage: 0, pageSize: "25", record: "", rawRow: "", filterRecord: "", filterColumn: "", filterValue: "",
      pageSort: "", pageDirection: "", pageFilter: "", pageSizeAtNavigation: "", pageFilterColumn: "", pageFilterValue: "",
    } } });
  }
  const rowError = allRows?.error ?? pageRows?.error;
  const errors = [...new Set([error, catalog?.error, columnScan?.error, located?.error, rowError].filter(Boolean))];

  return <section className="dp-table-browser" lang="ru" aria-label="Браузер таблиц">
    <div className="tb-workspace">
      {(catalog?.data?.length ?? 0) > 1 && <nav className="tb-table-nav" aria-label="Таблицы">
        {catalog?.data?.map(({ table_name, relation_type }) => {
          const selected = table_name === tableName;
          return <button key={table_name} className="tb-table-tab" type="button" aria-current={selected ? "page" : undefined}
            onClick={() => { if (!selected) navigateTable(table_name); }}>
            <span className="tb-nav-copy"><strong>{table_name}</strong></span>
            <span data-object-type={relation_type}>{relation_type.toUpperCase()}</span>
          </button>;
        })}
      </nav>}
      <header className="tb-heading"><div className="tb-title-line"><h1>{tableName}</h1>
        {object && <span data-object-type={object.relation_type}>{object.relation_type.toUpperCase()}</span>}
      </div></header>
      {errors.map(message => <p key={message} role="alert">{message}</p>)}
      {!catalog?.data && !catalog?.error && <p role="status">Загрузка каталога…</p>}
      {catalog?.data && !object && <p>Таблица не найдена в каталоге.</p>}
      {object && !columns && !columnScan?.error && <p role="status">Загрузка схемы…</p>}
      {object && columns && <section className="tb-browser-panel" aria-label="Данные таблицы">
        <div className="tb-toolbar">
          <label className="tb-field">
            <span>Строк на странице</span>
            <select value={pageSize} onChange={event => update({ pageSize: event.currentTarget.value, browsePage: 0 })}>
              {pageSizes.map(option => <option key={option} value={option}>{option}</option>)}
            </select>
          </label>
          <TableFilters columns={columns.map(({ column_name }) => ({ field: column_name, label: column_name }))}
            filters={filters} onApply={applyFilters} />
          {recordFilter && <button className="tb-control" type="button" onClick={() => update({ filterRecord: "", browsePage: 0 })}>
            Снять фильтр по ключу записи
          </button>}
        </div>
        {!rows && !rowError && <p role="status">Загрузка строк…</p>}
        {rows?.length === 0 && <div className="tb-empty"><p>По выбранным параметрам строк нет.</p></div>}
        <BrowserGrid rows={rows ?? []} columns={columns} anchor={anchor} hidden={hidden} widths={widths.get(tableName)}
          sorts={sorts} sortColumn={sortColumn} toggleColumn={toggleColumn} resizeColumn={resizeColumn}
          filterCell={filterCell} selectRow={key => update({ ...pageContext, rawRow: key, record: "", browsePage: page })} />
        {Boolean(rows?.length) && <footer className="tb-pager-bar">
          <span>Строки {start + 1}–{start + rows!.length}</span>
          <div className="tb-pager-controls" role="group" aria-label="Пагинация">
            <button type="button" className="tb-control" aria-label="Предыдущая страница" disabled={page <= 1}
              onClick={() => update({ ...pageContext, browsePage: page - 1 })}>‹</button>
            <span>Страница {page}</span>
            <button type="button" className="tb-control" aria-label="Следующая страница" disabled={page >= lastPage}
              onClick={() => update({ ...pageContext, browsePage: page + 1 })}>›</button>
          </div>
        </footer>}
        {anchorKey && anchorIndex < 0 && (ordered || located?.data === null) && <div className="tb-hidden-focus">
          <p>Выбранная строка отсутствует в таблице или скрыта фильтром.</p>
        </div>}
        {anchorKey && <div className="tb-anchor"><span>Выбранная строка <code>{anchorKey}</code></span></div>}
        <Schema table={object} columns={columns} />
      </section>}
    </div>
  </section>;
}
