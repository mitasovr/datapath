import { expect, test } from "vitest";
import type { PhysicalCell, PhysicalRow } from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/table-browser-query.js";
import { buildWideTable } from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/table-browser-wide.js";

const roles = { row: "item", field: "attribute", version: "revision", value: "payload" };
type Value = [PhysicalCell["cell_type"], PhysicalCell["cell_value"]];

function row(
  ordinal: number, id: Value, field: string | Value, version: Value, value: Value,
): PhysicalRow {
  const key = String(ordinal);
  const values: [string, Value][] = [
    [roles.row, id], [roles.field, typeof field === "string" ? ["text", field] : field],
    [roles.version, version], [roles.value, value],
  ];
  return {
    key,
    cells: new Map(values.map(([column_name, [cell_type, cell_value]], column_ordinal) => [
      column_name, { column_name, column_ordinal, row_key: key, row_ordinal: ordinal, cell_type, cell_value },
    ])),
  };
}

test("pivots the maximum typed version and uses the later input row for ties", () => {
  const id: Value = ["text", "item-1"];
  const observations = [
    row(1, id, "size", ["integer", "9007199254740993"], ["text", "new"]),
    row(2, id, "size", ["integer", "9007199254740992"], ["text", "old"]),
    row(3, id, "color", ["null", null], ["text", "unknown version"]),
    row(4, id, "color", ["real", "0.5"], ["text", "green"]),
    row(5, id, "color", ["real", "0.5"], ["blob", "AABB"]),
  ];

  const result = buildWideTable(observations, roles, []);
  expect(result.fields).toEqual(["size", "color"]);
  expect(result.rows).toHaveLength(1);
  expect(result.rows[0].cells.get("size")).toBe(observations[0].cells.get("payload"));
  expect(result.rows[0].cells.get("color")).toBe(observations[4].cells.get("payload"));
});

test("keeps typed identifiers distinct and orders only observed fields", () => {
  const result = buildWideTable([
    row(1, ["null", null], "__proto__", ["integer", "1"], ["text", "a"]),
    row(2, ["integer", "1"], "first", ["integer", "1"], ["text", "b"]),
    row(3, ["text", "1"], "first", ["integer", "1"], ["null", null]),
    row(4, ["null", null], "", ["text", "v2"], ["text", "d"]),
    row(5, ["null", null], "", ["text", "v1"], ["text", "e"]),
  ], roles, ["absent", "first", "first"]);

  expect(result.fields).toEqual(["first", "__proto__", ""]);
  expect(new Set(result.rows.map(row => row.key)).size).toBe(3);
  expect(result.rows.map(row => [row.id.cell_type, row.id.cell_value])).toEqual([
    ["null", null], ["integer", "1"], ["text", "1"],
  ]);
  expect(result.rows[0].cells.get("")?.cell_value).toBe("d");
  expect(result.rows[0].cells.has("first")).toBe(false);
  expect(result.rows[2].cells.get("first")?.cell_type).toBe("null");
});

test("returns no rows or fields for empty input", () => {
  expect(buildWideTable([], roles, ["preferred"])).toEqual({ fields: [], rows: [] });
});

test("keeps typed fields distinct when their display labels match", () => {
  const id: Value = ["text", "item"];
  const version: Value = ["integer", "1"];
  const fields: (string | Value)[] = [
    ["null", null], "NULL", ["integer", "1"], ["real", "1"], "1", "1 (integer)", "1 (integer 2)",
  ];
  const result = buildWideTable(fields.map((field, index) =>
    row(index, id, field, version, ["text", String(index)])), roles, ["1", "NULL"]);

  expect(result.fields).toEqual(["1", "NULL", "NULL (null)", "1 (integer 3)", "1 (real)", "1 (integer)", "1 (integer 2)"]);
  expect(result.rows[0].cells.size).toBe(fields.length);
  expect(result.rows[0].cells.get("NULL")?.cell_value).toBe("1");
  expect(result.rows[0].cells.get("1")?.cell_value).toBe("4");
  expect(result.rows[0].cells.get("1 (integer 3)")?.cell_value).toBe("2");
});
