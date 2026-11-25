import React, { useId, useState, type FormEvent, type ReactNode } from "react";

export type TableSort = { field: string; direction: "asc" | "desc" };
export type TableFilter = { field: string; value: string; exact?: true; storageType?: "null" | "integer" | "real" | "text" | "blob" };
type FilterColumn = { field: string; label: string };

export const collapsedColumnWidth = 34;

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
  const sortLabel = direction === "asc" ? "по возрастанию" : "по убыванию";
  const accessibleName = direction
    ? `Сортировка ${label} ${sortLabel}, приоритет ${index + 1}`
    : `Сортировать по колонке ${label}`;
  const visibilityLabel = `${collapsed ? "Показать" : "Скрыть"} колонку ${label}`;
  const heading = onSort ? <button type="button" className="tb-sort-column" aria-label={accessibleName}
      title={accessibleName} data-sorted={Boolean(direction) || undefined} onClick={onSort}>
      <span className="tb-column-label">{children}</span>
      <span className="tb-sort-indicator" aria-hidden="true">
        {direction === "asc" ? "↑" : direction === "desc" ? "↓" : "↕"}
        {direction && <sup>{index + 1}</sup>}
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
  const formId = useId();
  const values = new Map(filters.map(filter => [filter.field, filter]));
  const labels = new Map(columns.map(column => [column.field, column.label]));

  function apply(next: TableFilter[]) {
    onApply(next);
    setEditing(false);
  }

  function submitFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const next = new Map(values);
    for (const { field } of columns) {
      const value = String(data.get(`field-${field}`) ?? "");
      if (!value) next.delete(field);
      else if (value !== next.get(field)?.value) next.set(field, { field, value });
    }
    apply([...next.values()]);
  }

  return <>
    <button type="button" className="tb-control tb-filter-toggle" aria-expanded={editing}
      aria-controls={editing ? formId : undefined} onClick={() => setEditing(open => !open)}>Фильтры</button>
    {filters.length > 0 && <ul className="tb-applied-filters" aria-label="Применённые фильтры">
      {filters.map(({ field, value }) => <li key={field}>
        <span>{labels.get(field) ?? field} = {value}</span>
        <button type="button" aria-label={`Снять фильтр ${labels.get(field) ?? field}`}
          onClick={() => apply(filters.filter(filter => filter.field !== field))}>×</button>
      </li>)}
      <li><button type="button" className="tb-clear-filters" onClick={() => apply([])}>Снять фильтры</button></li>
    </ul>}
    {editing && <form className="tb-filter-editor" id={formId} aria-label="Настроить фильтры" onSubmit={submitFilters}>
      <p>Точные значения в JSON, например 8, "EUR" или null.</p>
      <div className="tb-filter-fields">
        {columns.map(({ field, label }) => <label key={field} className="tb-field">
          <span>{label}</span>
          <input name={`field-${field}`} defaultValue={values.get(field)?.value ?? ""} />
        </label>)}
      </div>
      <button type="submit" className="tb-control">Применить фильтры</button>
    </form>}
  </>;
}
