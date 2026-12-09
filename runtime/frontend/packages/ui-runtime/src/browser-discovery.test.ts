import { afterEach, expect, test, vi } from "vitest";
import { discoverBrowserProviders, selectBrowserProvider } from "./browser-discovery.js";

const scalar = (name: string) => ({ kind: "SCALAR", name });
const input = (name: string) => ({ kind: "INPUT_OBJECT", name });
const list = (ofType: object) => ({ kind: "LIST", ofType });
const required = (ofType: object) => ({ kind: "NON_NULL", ofType });
const field = (name: string, type: object) => ({ name, type });
const names = ["kind", "table_name", "relation_type", "relation_sql", "row_count", "column_name",
  "column_ordinal", "declared_type", "row_key", "row_ordinal", "cell_type", "cell_value"];
const order = ["kind", "table_name", "row_ordinal", "column_ordinal"];
const filters = ["kind", "table_name", "row_key", "column_name", "cell_value"];

function root(name: string) {
  return {
    ...field(name, list(required({ kind: "OBJECT", name: "PublishedRows" }))),
    args: [
      field("where", input("PublishedFilter")), field("order_by", list(required(input("PublishedSort")))),
      field("limit", scalar("Int")), field("offset", scalar("Int")),
    ],
  };
}

function schema(roots = [root("inventory__imports__east_zone__browse_table")]) {
  const direction = { kind: "ENUM", name: "SortingDirection" };
  return {
    queryType: { fields: roots },
    types: [
      { name: "PublishedRows", fields: names.map(name => field(name,
        scalar(["row_count", "column_ordinal", "row_ordinal"].includes(name) ? "Int" : "String"))) },
      { name: "PublishedFilter", inputFields: filters.map(name => field(name, input("StringComparison"))) },
      { name: "StringComparison", inputFields: [field("_eq", scalar("String"))] },
      { name: "PublishedSort", inputFields: order.map(name => field(name, direction)) },
      { name: "SortingDirection", enumValues: [{ name: "asc" }, { name: "desc" }] },
    ],
  };
}

function mockSchema(value: ReturnType<typeof schema>) {
  const fetch = vi.fn(async () => Response.json({ data: { __schema: value } }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

const signal = new AbortController().signal;
afterEach(() => vi.unstubAllGlobals());

test("discovers a mapped resource and uses actual argument types in its parameterized document", async () => {
  const fetch = mockSchema(schema());
  const providers = await discoverBrowserProviders(signal, "/graphql", { inventory__imports__east_zone__: { id: "warehouse_files", scope: "east_zone" } });
  expect(fetch).toHaveBeenCalledWith("/graphql", expect.objectContaining({ method: "POST", signal }));
  expect(providers).toEqual([expect.objectContaining({
    id: "warehouse_files", scope: "east_zone", field: "inventory__imports__east_zone__browse_table",
  })]);
  expect(providers[0].document).toContain("$where: PublishedFilter");
  expect(providers[0].document).toContain("$order_by: [PublishedSort!]");
  expect(providers[0].document).toContain("records: inventory__imports__east_zone__browse_table(");
  expect(providers[0].document).toContain("order_by: $order_by");
  expect(providers[0].document).toContain("{column_ordinal: asc}");
  expect(selectBrowserProvider(providers, "east_zone")).toBe(providers[0]);
});

test("rejects unscoped, malformed and incompatible fields, and roots outside the ownership map", async () => {
  const invalid = root("main__missing_offset__browse_table");
  invalid.args.pop();
  const extra = root("main__required_extra__browse_table");
  extra.args.push(field("unhandled", required(scalar("String"))));
  mockSchema(schema([root("unscoped__browse_table"), root("main__unknown__browse_table"), invalid, extra,
    root("main__oops { id }__browse_table")]));
  expect(await discoverBrowserProviders(signal, "/graphql", {
    unscoped__: { id: "unscoped", scope: "unscoped" },
    main__missing_offset__: { id: "missing", scope: "missing_offset" },
    main__required_extra__: { id: "extra", scope: "required_extra" },
    "main__oops { id }__": { id: "unsafe", scope: "unsafe" },
  })).toEqual([]);
});

test("requires compatible record, comparison and order types", async () => {
  const wrongRecord = schema();
  wrongRecord.types[0].fields = wrongRecord.types[0].fields?.filter(field => field.name !== "cell_value");
  mockSchema(wrongRecord);
  expect(await discoverBrowserProviders(signal)).toEqual([]);

  const wrongComparison = schema();
  wrongComparison.types[2].inputFields = [field("_eq", scalar("Int"))];
  mockSchema(wrongComparison);
  expect(await discoverBrowserProviders(signal)).toEqual([]);

  const wrongDirection = schema();
  wrongDirection.types[4].enumValues = [{ name: "desc" }];
  mockSchema(wrongDirection);
  expect(await discoverBrowserProviders(signal)).toEqual([]);
});

test("only selects a default or scope when it identifies a single provider", async () => {
  mockSchema(schema([root("first__shared__browse_table"), root("second__shared__browse_table")]));
  const providers = await discoverBrowserProviders(signal);
  expect(selectBrowserProvider(providers)).toBeUndefined();
  expect(selectBrowserProvider(providers, "shared")).toBeUndefined();
  expect(selectBrowserProvider(providers, "second")?.field).toBe("second__shared__browse_table");
  expect(selectBrowserProvider(providers, "unknown")).toBeUndefined();
  expect(selectBrowserProvider(providers.slice(0, 1))).toBe(providers[0]);
});

test("reports GraphQL and malformed introspection responses", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ errors: [{ message: "introspection denied" }] })));
  await expect(discoverBrowserProviders(signal)).rejects.toThrow("introspection denied");
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: {} })));
  await expect(discoverBrowserProviders(signal)).rejects.toThrow("introspection");
});

test("builds a separate row-cell document only for providers exposing the relationship", async () => {
  const withRelationship = schema();
  withRelationship.types[0].fields?.push(field("row_cells",
    list(required({ kind: "OBJECT", name: "PublishedRows" }))));
  mockSchema(withRelationship);
  const [provider] = await discoverBrowserProviders(signal);
  expect(provider.rowCellsDocument).toContain("row_cells {");
  expect(provider.document).not.toContain("row_cells");

  mockSchema(schema());
  expect((await discoverBrowserProviders(signal))[0].rowCellsDocument).toBeUndefined();
});
