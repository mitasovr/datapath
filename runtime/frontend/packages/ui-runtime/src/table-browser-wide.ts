import { comparePhysicalCells, formatCell, type PhysicalCell, type PhysicalRow } from "./table-browser-query.js";

type WideTableRoles = { row: string; field: string; version: string; value: string };
type Observation = { version: PhysicalCell; value: PhysicalCell };

function typedKey(cell: PhysicalCell) {
  return JSON.stringify([cell.cell_type, cell.cell_value]);
}

function fieldNames(fields: ReadonlyMap<string, PhysicalCell>) {
  const entries = Array.from(fields, ([key, cell]) => ({
    key, type: cell.cell_type, label: cell.cell_value === null || cell.cell_type === "blob" ? formatCell(cell) : cell.cell_value,
  }));
  const owners = new Map<string, string>();
  for (const { key, type, label } of entries) {
    if (type === "text" || !owners.has(label)) owners.set(label, key);
  }
  const occupied = new Set(owners.keys());
  return new Map(entries.map(({ key, type, label }) => {
    if (owners.get(label) === key) return [key, label];
    let name = `${label} (${type})`;
    for (let suffix = 2; occupied.has(name); suffix++) name = `${label} (${type} ${suffix})`;
    occupied.add(name);
    return [key, name];
  }));
}

export function buildWideTable(rows: PhysicalRow[], roles: WideTableRoles, order: readonly string[]) {
  const fields = new Map<string, PhysicalCell>();
  const groups = new Map<string, { id: PhysicalCell; observations: Map<string, Observation> }>();
  for (const row of rows) {
    const id = row.cells.get(roles.row);
    const field = row.cells.get(roles.field);
    const version = row.cells.get(roles.version);
    const value = row.cells.get(roles.value);
    if (!id || !field || !version || !value) continue;

    const fieldKey = typedKey(field);
    const key = typedKey(id);
    fields.set(fieldKey, field);
    let group = groups.get(key);
    if (!group) {
      group = { id, observations: new Map() };
      groups.set(key, group);
    }

    const previous = group.observations.get(fieldKey);
    if (!previous || comparePhysicalCells(version, previous.version) >= 0) {
      group.observations.set(fieldKey, { version, value });
    }
  }

  const names = fieldNames(fields);
  const remaining = new Set(names.values());
  const preferred = order.filter(name => remaining.delete(name));
  return {
    fields: [...preferred, ...remaining],
    rows: Array.from(groups, ([key, { id, observations }]) => ({
      key, id, cells: new Map(Array.from(observations, ([fieldKey, { value }]) => [names.get(fieldKey)!, value])),
    })),
  };
}
