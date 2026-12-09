// @vitest-environment happy-dom
import React from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";
import { TableBrowserView } from "./table-browser.js";

const directory = resolve(process.cwd(), "../../examples/ui-vega/.datapath/resources/table_browser");
const read = (file: string) => readFileSync(resolve(directory, file), "utf8");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

function compiledResource(recordKeyColumns?: Record<string, string>) {
  const interfaces = {
    home: { root: "outlet", elements: { outlet: { type: "Outlet", props: {}, children: [] } } },
    main: { root: "browser", elements: {
      browser: { type: "TableBrowser", props: { queryPrefix: "fixture__", recordKeyColumns }, children: [] },
    } },
  };
  const queries = {
    fixture__physical: {
      id: "fixture__physical",
      document: "query FixtureProvider { records: fixture_provider__physical { kind } }",
    },
  };
  const routes = JSON.parse(read("routes.json"));
  routes.root.children = [{ id: "browse", path: ":table", interface: "main" }];
  return {
    id: "table_browser", interfaces, interface: interfaces.home, queries, routes,
  } as CompiledResource;
}

const columns = ["key", "group", "amount", "payload", "code"];
const values = [
  ["alpha", "A", "9007199254740993", null, "A-001"],
  ["beta", "A", "9007199254740992", "null", "A-002"],
  ["gamma", "B", "2", "", "B-001"],
  ["delta", "A", "-1", "null", "A-003"],
  ["epsilon", "B", "4", "00FF", "B-002"],
];

function fixture(table: string, search = "", damaged = false, emptyColumns = columns, recordKeyColumns?: Record<string, string>) {
  const tables = [
    { table_name: "sample", relation_type: "table", relation_sql: "CREATE TABLE sample (...)", row_count: values.length },
    { table_name: "sample_empty", relation_type: "view", relation_sql: "CREATE VIEW sample_empty AS SELECT ...", row_count: 0 },
  ];
  const requests: { query: string; variables: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    const { query, variables } = JSON.parse(String(init?.body));
    requests.push({ query, variables });
    const kind = variables.where?.kind?._eq;
    const tableName = variables.where?.table_name?._eq;
    const rowKey = variables.where?.row_key?._eq;
    const matchingValue = variables.where?.cell_value?._eq;
    const matchingColumn = variables.where?.column_name?._eq;
    const schema = (tableName === "sample_empty" ? emptyColumns : columns).map((column_name, column_ordinal) => ({
      kind: "column", table_name: tableName, column_name, column_ordinal, declared_type: column_name === "amount" ? "INTEGER" : "TEXT",
    }));
    const cells = tableName === "sample" ? values.flatMap((row, i) => row.map((cell_value, j) => ({
      kind: "cell", table_name: tableName, column_name: columns[j], column_ordinal: j,
      row_key: `key-${i}`, row_ordinal: i + 1,
      cell_type: cell_value === null ? "null" : j === 2 ? "integer" : i === 4 && j === 3 ? "blob" : "text", cell_value,
    }))) : [];
    const source = kind === "table" ? tables : kind === "column" ? schema
      : rowKey ? cells.filter(cell => cell.row_key === rowKey)
      : matchingValue !== undefined ? cells.filter(cell => cell.cell_value === matchingValue && (!matchingColumn || matchingColumn === cell.column_name))
      : damaged ? cells.slice(0, -1) : cells;
    // Force response boundaries in the middle of physical rows.
    const offset = variables.offset ?? 0;
    const records = source.slice(offset, offset + Math.min(7, variables.limit ?? 1000));
    return { ok: true, json: async () => ({ data: { records } }) };
  }));
  window.history.replaceState(null, "", `/${table}${search}`);
  render(<ResourceRenderer resource={compiledResource(recordKeyColumns)} />);
  return requests;
}

function grid() {
  return within(screen.getByRole("table", { name: "Table rows" }));
}

test("shows the physical columns of an empty view with wide mode unavailable until roles are configured", async () => {
  const requests = fixture("sample_empty");
  await screen.findByText("No rows match the selected options.");
  expect(grid().getAllByRole("columnheader").map(header => header.getAttribute("aria-label"))).toEqual(columns);
  expect(screen.queryByRole("group", { name: "Table layout" })).toBeNull();
  expect(screen.getByText("CREATE VIEW sample_empty AS SELECT ...")).toBeTruthy();
  expect(requests.every(({ query }) => query.includes("fixture_provider__physical"))).toBe(true);
});

test("configures distinct wide roles in column headers and retains them across layout changes", async () => {
  fixture("sample", "?pageSize=2");
  await screen.findByText("alpha");
  expect(screen.queryByRole("button", { name: "Wide" })).toBeNull();
  for (const [column, role] of [["group", "row"], ["key", "field"], ["amount", "version"], ["payload", "value"]]) {
    fireEvent.change(grid().getByRole("combobox", { name: `Column role for ${column}` }), { target: { value: role } });
  }
  fireEvent.click(screen.getByRole("button", { name: "Wide" }));
  await screen.findByRole("columnheader", { name: "epsilon" });
  expect(grid().getAllByRole("row")).toHaveLength(3);
  expect((screen.getByRole("button", { name: "Next page" }) as HTMLButtonElement).disabled).toBe(true);
  const search = new URLSearchParams(location.search);
  expect(search.get("layout")).toBe("wide");
  expect(search.get("pivotRow")).toBe("group");
  fireEvent.click(screen.getByRole("button", { name: "Physical" }));
  await screen.findByText("alpha");
  expect((grid().getByRole("combobox", { name: "Column role for group" }) as HTMLSelectElement).value).toBe("row");
  fireEvent.click(screen.getByRole("button", { name: "sample_empty VIEW" }));
  await screen.findByText("No rows match the selected options.");
  for (const key of ["pivotRow", "pivotField", "pivotVersion", "pivotValue", "pivotOrder"]) {
    expect(new URLSearchParams(location.search).get(key) ?? "").toBe("");
  }
  expect(screen.queryByRole("group", { name: "Table layout" })).toBeNull();
});

test("restores wide layout and anchor from the URL, filters source rows, and persists wide column order", async () => {
  const filter = encodeURIComponent(JSON.stringify(["group", "A"]));
  const sort = encodeURIComponent(JSON.stringify(["amount", "asc"]));
  fixture("sample", `?layout=wide&pivotRow=group&pivotField=key&pivotVersion=amount&pivotValue=payload&pivotOrder=beta&browseFilters=${filter}&browseOrder=${sort}&rawRow=key-3`);
  const headers = () => grid().getAllByRole("columnheader").map(header => header.getAttribute("aria-label"));
  await screen.findByRole("columnheader", { name: "beta" });
  expect(headers()).toEqual(["group", "beta", "delta", "alpha"]);
  expect(grid().getByText("A").closest("tr")?.getAttribute("aria-current")).toBe("true");
  expect(grid().getByText("NULL")).toBeTruthy();
  fireEvent.click(grid().getByRole("button", { name: "Move column alpha left" }));
  expect(headers()).toEqual(["group", "beta", "alpha", "delta"]);
  expect(new URLSearchParams(location.search).getAll("pivotOrder")).toEqual(["beta", "alpha", "delta"]);
});

test("falls back to physical layout for stale and duplicate wide roles in the URL", async () => {
  fixture("sample", "?layout=wide&pivotRow=group&pivotField=group&pivotVersion=missing&pivotValue=payload");
  await screen.findByText("alpha");
  expect(screen.getByRole("table", { name: "Table rows" }).getAttribute("data-layout")).toBe("physical");
  expect(screen.queryByRole("button", { name: "Wide" })).toBeNull();
});

test("resets scoped column selections when switching physical tables", async () => {
  fixture("sample", "?column=key&column=payload&hiddenColumn=payload&foreign=keep");
  await screen.findByRole("button", { name: /Rows with value alpha/ });
  expect(grid().getByRole("button", { name: "Show column payload" })).toBeTruthy();
  const header = () => screen.getByRole("heading", { level: 1 }).parentElement!;
  expect(within(header()).getByText("TABLE")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "sample_empty VIEW" }));
  await screen.findByText("No rows match the selected options.");
  expect(within(header()).getByText("VIEW")).toBeTruthy();
  for (const column of columns) {
    expect(grid().getByRole("button", { name: `Hide column ${column}` })).toBeTruthy();
  }
  const search = new URLSearchParams(location.search);
  for (const key of ["column", "hiddenColumn", "browseOrder", "browseFilters"]) {
    expect(search.has(key)).toBe(false);
  }
  expect(search.get("foreign")).toBe("keep");
});

test("opens columns from an old switch URL containing an encoded empty array", async () => {
  fixture("sample_empty", "?column=%5B%5D");
  await screen.findByText("No rows match the selected options.");
  for (const column of columns) {
    expect(grid().getByRole("button", { name: `Hide column ${column}` })).toBeTruthy();
  }
});

test("preserves a legacy selection of a physical column named []", async () => {
  fixture("sample_empty", "?column=%5B%5D", false, ["[]", "other"]);
  await screen.findByText("No rows match the selected options.");
  expect(grid().getByRole("button", { name: "Hide column []" })).toBeTruthy();
  expect(grid().getByRole("button", { name: "Show column other" })).toBeTruthy();
});

test("reassembles response batches, then applies complete-row filtering and multi-sort before paging", async () => {
  const requests = fixture("sample", "?pageSize=2");
  await screen.findByRole("button", { name: /Rows with value alpha/ });
  expect(requests.filter(({ variables }) => (variables.where as { kind?: { _eq: string } })?.kind?._eq === "cell")
    .map(({ variables }) => variables.offset)).toEqual([0, 7]);
  fireEvent.click(grid().getByRole("button", { name: "Sort by column group" }));
  await screen.findByRole("button", { name: /Rows with value gamma/ });
  fireEvent.click(grid().getByRole("button", { name: "Sort by column amount" }));
  const first = grid().getAllByRole("row")[1];
  expect(within(first).getByRole("button", { name: /Rows with value epsilon/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(grid().getAllByRole("row")[1].textContent).toContain("9007199254740993");
  fireEvent.click(grid().getAllByRole("button", { name: /Rows with value A in field group/ })[0]);
  expect(screen.getByText("Page 1")).toBeTruthy();
  expect(grid().queryByText("epsilon")).toBeNull();
  expect(grid().getAllByRole("row").slice(1).map(row => row.textContent)).toEqual([
    expect.stringContaining("alpha"), expect.stringContaining("beta"),
  ]);
});

test("preserves exact value clicks, resize, hide, and key drilldown across URL state", async () => {
  const requests = fixture("sample", "?pageSize=2&rawRow=key-3");
  const delta = await screen.findByRole("button", { name: /Rows with value delta/ });
  expect(delta.closest("tr")?.getAttribute("aria-current")).toBe("true");
  expect(requests.some(({ variables }) => (variables.where as { row_key?: { _eq: string } })?.row_key?._eq === "key-3")).toBe(true);
  expect(screen.getByText("Page 2")).toBeTruthy();
  const resize = grid().getByRole("separator", { name: "Column width for payload" });
  fireEvent.keyDown(resize, { key: "ArrowRight" });
  expect(resize.getAttribute("aria-valuenow")).toBe("176");
  fireEvent.click(grid().getByRole("button", { name: "Hide column payload" }));
  expect(new URLSearchParams(location.search).get("hiddenColumn")).toBe("payload");
  fireEvent.click(grid().getByRole("button", { name: "Show column payload" }));
  fireEvent.click(within(delta.closest("tr")!).getByRole("button", { name: /Rows with value null in field payload/ }));
  expect(await screen.findAllByRole("button", { name: /Rows with value null in field payload/ })).toHaveLength(2);
  expect(grid().queryByText("alpha")).toBeNull();
  expect(JSON.parse(new URLSearchParams(location.search).get("browseFilters")!)).toEqual(["payload", '"null"', true, "text"]);
});

test("reports an incomplete scan without rendering the incomplete grid as results", async () => {
  fixture("sample", "?pageSize=5", true);
  expect((await screen.findByRole("alert")).textContent).toContain("Could not retrieve all table rows");
  expect(grid().queryByText("alpha")).toBeNull();
});

test("opens a native drilldown using the provider-declared record column", async () => {
  const requests = fixture("sample", "?pageSize=2&record=B-002", false, columns, { sample: "code" });
  const epsilon = await screen.findByRole("button", { name: /Rows with value epsilon/ });
  expect(epsilon.closest("tr")?.getAttribute("aria-current")).toBe("true");
  expect(requests.some(({ variables }) => (variables.where as { column_name?: { _eq: string } })
    ?.column_name?._eq === "code")).toBe(true);
  expect(screen.getByText("Page 3")).toBeTruthy();
  fireEvent.click(grid().getByRole("button", { name: "Select row key-4" }));
  expect(new URLSearchParams(location.search).get("rawRow")).toBe("key-4");
  expect(screen.getByText("Page 3")).toBeTruthy();
});

test("displays and filters a BLOB with its complete hexadecimal bytes", async () => {
  fixture("sample", "?pageSize=5");
  const value = await screen.findByRole("button", { name: "Rows with value X'00FF' in field payload" });
  expect(value.textContent).toBe("X'00FF'");
  fireEvent.click(value);
  expect(await screen.findAllByRole("button", { name: /Rows with value epsilon/ })).toHaveLength(1);
  expect(grid().getAllByRole("row")).toHaveLength(2);
  expect(JSON.parse(new URLSearchParams(location.search).get("browseFilters")!)).toEqual(["payload", "X'00FF'", true, "blob"]);
});

test("does not infer native record columns from column names", async () => {
  const requests = fixture("sample", "?pageSize=2&record=epsilon");
  await screen.findByText("alpha");
  expect(grid().queryByText("epsilon")).toBeNull();
  expect(requests.some(({ variables }) => Object.hasOwn(variables.where as object, "cell_value"))).toBe(false);
});

test("filters native records using the provider-declared column", async () => {
  fixture("sample", "?filterRecord=B-002", false, columns, { sample: "code" });
  await screen.findByText("epsilon");
  expect(grid().getAllByRole("row")).toHaveLength(2);
});

test.each(["wide", "physical"] as const)("loads only matching row cells in %s", async (layout) => {
  const cells = values.flatMap((row, i) => row.map((cell_value, j) => ({
    column_name: columns[j], column_ordinal: j, row_key: `key-${i}`, row_ordinal: i + 1,
    cell_type: cell_value === null ? "null" : j === 2 ? "integer" : "text", cell_value,
  })));
  const catalog = [{ table_name: "sample", relation_type: "table", row_count: values.length }];
  const schema = columns.map((column_name, column_ordinal) => ({ column_name, column_ordinal }));
  const readPhysical = vi.fn(async <Row,>(input: Record<string, unknown>) => {
    const { kind } = input.where as { kind: { _eq: string } };
    expect(kind._eq).not.toBe("cell");
    return (input.offset !== 0 ? [] : kind._eq === "table" ? catalog : schema) as Row[];
  });
  const readRowCells = vi.fn(async <Row,>(input: Record<string, unknown>) => {
    expect(input.where).toMatchObject({
      kind: { _eq: "cell" }, table_name: { _eq: "sample" },
      column_name: { _eq: "group" }, cell_value: { _eq: "A" },
    });
    if (input.offset !== 0) return [];
    return cells.filter(cell => cell.column_name === "group" && cell.cell_value === "A").map(cell => ({
      row_key: cell.row_key, row_ordinal: cell.row_ordinal,
      row_cells: cells.filter(other => other.row_key === cell.row_key).reverse(),
    })) as Row[];
  });
  render(<TableBrowserView table="sample" browseRoute="browse" dispatch={() => undefined}
    read={readPhysical} readRowCells={readRowCells}
    search={{ layout, pivotRow: "group", pivotField: "key", pivotVersion: "amount",
      pivotValue: "payload", browseFilters: [JSON.stringify(["group", "A"])],
      browseOrder: layout === "physical" ? [JSON.stringify(["amount", "asc"])] : undefined }} />);
  if (layout === "wide") {
    await screen.findByRole("columnheader", { name: "delta" });
    expect(grid().getAllByRole("columnheader").map(header => header.getAttribute("aria-label")))
      .toEqual(["group", "alpha", "beta", "delta"]);
    expect(grid().getAllByRole("row")).toHaveLength(2);
  } else {
    await screen.findByText("delta");
    expect(grid().getAllByRole("row").slice(1).map(row => within(row).getAllByRole("cell")[0]?.querySelector(".tb-cell-value")?.textContent))
      .toEqual(["delta", "beta", "alpha"]);
  }
  expect(readRowCells).toHaveBeenCalledTimes(2);
});
