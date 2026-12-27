import { useEffect, useState } from "react";
import type { TableFilter, TableSort } from "./table-browser-controls.js";

interface ScanSignal { aborted: boolean; throwIfAborted(): void }

export interface PhysicalTable {
  table_name: string;
  relation_type: "table" | "view";
  relation_sql: string | null;
  row_count: number;
}

export interface PhysicalColumn {
  column_name: string;
  column_ordinal: number;
  declared_type: string | null;
}

type CellType = "null" | "integer" | "real" | "text" | "blob";

export interface PhysicalCell {
  column_name: string;
  column_ordinal: number;
  row_key: string;
  row_ordinal: number;
  cell_type: CellType;
  cell_value: string | null;
}

export interface PhysicalRow {
  key: string;
  cells: Map<string, PhysicalCell>;
}

export type ReadPhysicalRecords = <Row>(
  variables: Record<string, unknown>, signal: ScanSignal,
) => Promise<Row[]>;

const batchSize = 1000;
const incomplete = "Could not retrieve all table rows";

async function readBatches<Row>(
  read: ReadPhysicalRecords, signal: ScanSignal, where: Record<string, unknown>,
  offset = 0, count?: number,
) {
  const rows: Row[] = [];
  while (count === undefined || rows.length < count) {
    signal.throwIfAborted();
    const limit = count === undefined ? batchSize : Math.min(batchSize, count - rows.length);
    const batch = await read<Row>({ where, limit, offset: offset + rows.length }, signal);
    if (batch.length > limit || (batch.length === 0 && count !== undefined)) throw new Error(incomplete);
    if (batch.length === 0) break;
    for (const row of batch) rows.push(row);
  }
  return rows;
}

export function useScan<Result>(
  read: ReadPhysicalRecords, key: string, load: (signal: ScanSignal) => Promise<Result>, enabled = true,
) {
  const [settled, setSettled] = useState<{ read: ReadPhysicalRecords; key: string; data?: Result; error?: string }>();
  useEffect(() => {
    if (!enabled) return;
    // The isolated fetch bridge does not accept a native AbortSignal.
    const signal = {aborted: false, throwIfAborted() {
      if (this.aborted) throw new Error("Scan cancelled");
    }};
    load(signal).then(data => {
      if (!signal.aborted) setSettled({ key, read, data });
    }).catch((error: unknown) => {
      if (!signal.aborted) {
        setSettled({ key, read, error: error instanceof Error ? error.message : String(error) });
      }
    });
    return () => { signal.aborted = true; };
    // key identifies every request argument. load is recreated by its caller on render.
  }, [read, key, enabled]);
  return enabled && settled?.read === read && settled.key === key ? settled : undefined;
}

export function usePhysicalCatalog(read: ReadPhysicalRecords, table?: string) {
  return useScan(read, JSON.stringify(["catalog", table]), async signal => {
    const where = { kind: { _eq: "table" }, ...(table === undefined ? {} : { table_name: { _eq: table } }) };
    const tables = table === undefined ? await readBatches<PhysicalTable>(read, signal, where)
      : await read<PhysicalTable>({ where, limit: 1, offset: 0 }, signal);
    if (new Set(tables.map(table => table.table_name)).size !== tables.length) throw new Error(incomplete);
    return tables;
  });
}

export function useCatalogLevel(read: ReadPhysicalRecords, parent?: string) {
  return useScan(read, JSON.stringify(["level", parent]), signal =>
    readBatches<Pick<PhysicalTable, "table_name" | "relation_type">>(read, signal, {
      kind: { _eq: "table" },
      ...(parent === undefined ? {} : { parent_table: { _eq: parent } }),
    }));
}

export function usePhysicalColumns(read: ReadPhysicalRecords, table?: string) {
  return useScan(read, table ?? "", async signal => {
    const columns = await readBatches<PhysicalColumn>(read, signal, {
      kind: { _eq: "column" }, table_name: { _eq: table },
    });
    columns.sort((left, right) => left.column_ordinal - right.column_ordinal);
    if (!columns.length || new Set(columns.map(column => column.column_name)).size !== columns.length
        || new Set(columns.map(column => column.column_ordinal)).size !== columns.length) {
      throw new Error("Could not retrieve the table schema");
    }
    return columns;
  }, table !== undefined);
}

export function usePhysicalAnchor(
  read: ReadPhysicalRecords, table: PhysicalTable | undefined, anchor: string | undefined, recordKeyColumn?: string,
) {
  return useScan(read, JSON.stringify([table?.table_name, anchor, recordKeyColumn]), async signal => {
    const where = { kind: { _eq: "cell" }, table_name: { _eq: table?.table_name } };
    const [byKey] = await read<PhysicalCell>({ where: { ...where, row_key: { _eq: anchor } }, limit: 1, offset: 0 }, signal);
    const cell = byKey ?? (recordKeyColumn ? (await readBatches<PhysicalCell>(read, signal, {
      ...where, column_name: { _eq: recordKeyColumn }, cell_value: { _eq: anchor },
    })).find(match => match.cell_type !== "blob") : undefined);
    if (!cell) return null;
    if (!Number.isSafeInteger(cell.row_ordinal) || cell.row_ordinal < 1 || cell.row_ordinal > table!.row_count
        || typeof cell.row_key !== "string") throw new Error(incomplete);
    return { key: cell.row_key, index: cell.row_ordinal - 1 };
  }, Boolean(table && anchor));
}

interface RowCellMatch {
  read: ReadPhysicalRecords;
  field: string;
  value: string;
}

export function usePhysicalRows(
  read: ReadPhysicalRecords, table: PhysicalTable | undefined, columns: PhysicalColumn[] | undefined,
  start: number, size?: number, match?: RowCellMatch,
) {
  const count = table && size === undefined ? table.row_count : size;
  const key = JSON.stringify([table?.table_name, table?.row_count, columns?.map(column => column.column_ordinal),
    start, count, match?.field, match?.value]);
  const reader = match?.read ?? read;
  return useScan(reader, key, async signal => {
    if (!table || !columns || count === undefined || !Number.isSafeInteger(count) || count < 0) {
      throw new Error(incomplete);
    }
    const where = { kind: { _eq: "cell" }, table_name: { _eq: table.table_name } };
    const width = columns.length;
    const matches = match && await readBatches<{
      row_key: string; row_ordinal: number; row_cells: PhysicalCell[];
    }>(reader, signal, { ...where, column_name: { _eq: match.field }, cell_value: { _eq: match.value } });
    const cells = matches
      ? matches.flatMap(row => {
        if (!Array.isArray(row.row_cells) || row.row_cells.length !== width) throw new Error(incomplete);
        return [...row.row_cells].sort((a, b) => a.column_ordinal - b.column_ordinal);
      })
      : await readBatches<PhysicalCell>(reader, signal, where, start * width, count * width);
    const rows: PhysicalRow[] = [];
    const keys = new Set<string>();
    let lastOrdinal = 0;
    for (let i = 0; i < (matches ? matches.length : count); i++) {
      const first = i * width;
      const rowKey = cells[first]?.row_key;
      const matchingRow = matches?.[i];
      const ordinal = matchingRow?.row_ordinal ?? start + i + 1;
      if (typeof rowKey !== "string" || keys.has(rowKey) || !Number.isSafeInteger(ordinal)
          || ordinal <= lastOrdinal || ordinal > table.row_count || (matchingRow && matchingRow.row_key !== rowKey)) {
        throw new Error(incomplete);
      }
      lastOrdinal = ordinal;
      keys.add(rowKey);
      const values = new Map<string, PhysicalCell>();
      for (const [j, column] of columns.entries()) {
        const cell = cells[first + j];
        if (!cell || cell.row_ordinal !== ordinal || cell.row_key !== rowKey
            || cell.column_ordinal !== column.column_ordinal || cell.column_name !== column.column_name
            || !isCellType(cell.cell_type) || (cell.cell_type === "null" ? cell.cell_value !== null : typeof cell.cell_value !== "string")) {
          throw new Error(incomplete);
        }
        values.set(column.column_name, cell);
      }
      rows.push({ key: rowKey, cells: values });
    }
    return rows;
  }, Boolean(table && columns));
}

export function isCellType(value: unknown): value is CellType {
  return value === "null" || value === "integer" || value === "real" || value === "text" || value === "blob";
}

export function formatCell(cell: PhysicalCell) {
  if (cell.cell_type === "null") return "NULL";
  if (cell.cell_type === "blob") return `X'${cell.cell_value}'`;
  return cell.cell_value === "" ? '""' : cell.cell_value!;
}

export function exactCellFilter(cell: PhysicalCell): TableFilter {
  return {
    field: cell.column_name,
    value: cell.cell_type === "text" ? JSON.stringify(cell.cell_value)
      : cell.cell_type === "null" ? "null" : formatCell(cell),
    exact: true,
    storageType: cell.cell_type,
  };
}

const integer = /^-?(?:0|[1-9]\d*)$/;
const blob = /^X'([0-9A-Fa-f]*)'$/i;

function filterValue(text: string): unknown {
  if (integer.test(text.trim())) return BigInt(text.trim());
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function serverTextMatch(filters: readonly TableFilter[], column?: string) {
  if (filters.some(filter => filter.sourceRow !== undefined)) return;
  for (const filter of filters) {
    if ((column && filter.field !== column)
        || (filter.storageType && filter.storageType !== "text")
        || blob.test(filter.value)) continue;
    const value = filterValue(filter.value);
    if (typeof value === "string") return { field: filter.field, value };
  }
  return undefined;
}

function readValue(cell: PhysicalCell) {
  if (cell.cell_type === "integer") return BigInt(cell.cell_value!);
  if (cell.cell_type === "real") return Number(cell.cell_value);
  return cell.cell_value;
}

function compare(left: string | number | bigint | null, right: string | number | bigint | null) {
  if (left === null || right === null) return 0;
  return left < right ? -1 : left > right ? 1 : 0;
}

const storageOrder: Record<CellType, number> = { null: 0, integer: 1, real: 1, text: 2, blob: 3 };

export function comparePhysicalCells(left: PhysicalCell, right: PhysicalCell) {
  return storageOrder[left.cell_type] - storageOrder[right.cell_type] || compare(readValue(left), readValue(right));
}

export function applyPhysicalOperations(
  rows: PhysicalRow[], sorts: readonly TableSort[], filters: readonly TableFilter[], record: string, recordKeyColumn?: string,
) {
  const conditions = filters.map(filter => ({
    ...filter,
    reference: filter.sourceRow === undefined ? undefined
      : rows.find(row => row.key === filter.sourceRow)?.cells.get(filter.field),
    parsed: filterValue(filter.value), hex: blob.exec(filter.value)?.[1]?.toUpperCase() }));
  const selected = rows.filter(row => (!record || row.key === record || matchesNativeRecord(row, record, recordKeyColumn)) &&
    conditions.every(({ field, value, exact, storageType, parsed, hex, sourceRow, reference }) => {
      const cell = row.cells.get(field);
      if (!cell || (storageType && cell.cell_type !== storageType)) return false;
      if (sourceRow !== undefined) {
        return cell.cell_type === reference?.cell_type && cell.cell_value === reference.cell_value;
      }
      if (cell.cell_type === "blob") return cell.cell_value === hex;
      if (cell.cell_type === "real" && storageType === "real") return cell.cell_value === value;
      const stored = readValue(cell);
      if (typeof stored === "number" && typeof parsed === "bigint") return compare(stored, parsed) === 0;
      if (typeof stored === "bigint" && typeof parsed === "number") return compare(stored, parsed) === 0;
      return stored === parsed || (!exact && parsed !== null && typeof parsed === "object" && stored === value);
    }));
  if (!sorts.length) return selected;
  return selected.map(row => ({ row, keys: sorts.map(sort => {
    const cell = row.cells.get(sort.field);
    return cell ? { storage: storageOrder[cell.cell_type], value: readValue(cell) } : undefined;
  }) })).sort((left, right) => {
    for (const [i, sort] of sorts.entries()) {
      const a = left.keys[i];
      const b = right.keys[i];
      if (!a || !b) continue;
      const order = a.storage - b.storage || compare(a.value, b.value);
      if (order) return sort.direction === "desc" ? -order : order;
    }
    return 0;
  }).map(({ row }) => row);
}

export function matchesNativeRecord(row: PhysicalRow, record: string, column?: string) {
  const cell = column === undefined ? undefined : row.cells.get(column);
  return cell?.cell_type !== "blob" && cell?.cell_value === record;
}
