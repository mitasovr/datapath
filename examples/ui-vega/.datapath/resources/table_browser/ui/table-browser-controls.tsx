import React, { useRef, useState, type ReactNode } from "react";

export type TableSort = { field: string; direction: "asc" | "desc" };
export type TableFilter = { field: string; value: string; sourceRow?: string; exact?: true; storageType?: "null" | "integer" | "real" | "text" | "blob" };
type FilterColumn = { field: string; label: string };

export function cycleTableSort(sorts: readonly TableSort[], field: string): TableSort[] {
  const current = sorts.find(sort => sort.field === field);
  if (!current) return [...sorts, { field, direction: "desc" }];
  if (current.direction === "asc") return sorts.filter(sort => sort.field !== field);
  return sorts.map(sort => sort.field === field ? { field, direction: "asc" } : sort);
}

export function TableColumnControls({ label, columnId, sorts, onSort, collapsed, onToggleVisibility, children }: {
  label: string;
  columnId: string;
  sorts: readonly TableSort[];
  onSort?: () => void;
  collapsed?: boolean;
  onToggleVisibility?: () => void;
  children: ReactNode;
}) {
  const index = sorts.findIndex(sort => sort.field === columnId);
  const direction = sorts[index]?.direction;
  const sortLabel = direction === "asc" ? "ascending" : "descending";
  const accessibleName = direction
    ? `Sort ${label} ${sortLabel}, priority ${index + 1}`
    : `Sort by column ${label}`;
  const visibilityLabel = `${collapsed ? "Show" : "Hide"} column ${label}`;
  const heading = onSort ? <button type="button" className="tb-sort-column" aria-label={accessibleName}
      title={accessibleName} data-sorted={Boolean(direction) || undefined} onClick={onSort}>
      <span className="tb-column-label">{children}</span>
      <span className="tb-sort-indicator" aria-hidden="true">
        {direction === "asc" ? "↑" : direction === "desc" ? "↓" : "↕"}
        {direction && <small>{index + 1}</small>}
      </span>
    </button> : <span className="tb-column-label">{children}</span>;
  return <div className="tb-header-controls">
    {collapsed ? null : heading}
    {onToggleVisibility && <button type="button" className="tb-toggle-column"
      aria-label={visibilityLabel} title={visibilityLabel} onClick={onToggleVisibility}>
      <span aria-hidden="true">{collapsed ? "+" : "−"}</span>
    </button>}
  </div>;
}

export function TableFilters({ columns, filters, onApply }: {
  columns: readonly FilterColumn[];
  filters: readonly TableFilter[];
  onApply: (filters: TableFilter[]) => void;
}) {
  const [editing, setEditing] = useState(false);
  const drafts = useRef(new Map<string, string>());
  const values = new Map(filters.map(filter => [filter.field, filter]));
  const labels = new Map(columns.map(column => [column.field, column.label]));

  function apply(next: TableFilter[]) {
    onApply(next);
    setEditing(false);
  }

  function submitFilters() {
    const next = new Map(values);
    for (const { field } of columns) {
      const value = drafts.current.get(field) ?? values.get(field)?.value ?? "";
      if (!value) next.delete(field);
      else if (value !== next.get(field)?.value) next.set(field, { field, value });
    }
    apply([...next.values()]);
  }

  return <>
    <button type="button" className="tb-control tb-filter-toggle" aria-expanded={editing}
      onClick={() => { drafts.current.clear(); setEditing(open => !open); }}>Filters</button>
    {filters.length > 0 && <ul className="tb-applied-filters" aria-label="Applied filters">
      {filters.map(({ field, value }) => <li key={field}>
        <span>{labels.get(field) ?? field} = {value}</span>
        <button type="button" aria-label={`Clear filter ${labels.get(field) ?? field}`}
          onClick={() => apply(filters.filter(filter => filter.field !== field))}>×</button>
      </li>)}
      <li><button type="button" className="tb-clear-filters" onClick={() => apply([])}>Clear filters</button></li>
    </ul>}
    {editing && <div role="form" className="tb-filter-editor" aria-label="Edit filters">
      <p>Exact JSON values such as 8, "EUR", or null.</p>
      <div className="tb-filter-fields">
        {columns.map(({ field, label }) => <div key={field} className="tb-field">
          <span>{label}</span>
          <input aria-label={label} onInput={e => drafts.current.set(field, e.currentTarget.value)} defaultValue={values.get(field)?.value ?? ""} />
        </div>)}
      </div>
      <button type="button" onClick={submitFilters} className="tb-control">Apply filters</button>
    </div>}
  </>;
}
