import { afterEach, describe, expect, test } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import Database from "better-sqlite3";
import { capabilities, openDatabase, query, schema, type Collection } from "./connector.js";

const databases: Array<ReturnType<typeof openDatabase>> = [];

afterEach(async () => {
  await Promise.all(databases.splice(0).map((database) => database.destroy()));
});

function fixture(): Collection[] {
  const path = join(mkdtempSync(join(tmpdir(), "datapath-sqlite-connector-")), "todos.sqlite");
  const writer = new Database(path);
  writer.exec("create table todo_list_state (uuid text not null, title text, done integer not null); insert into todo_list_state values ('a', 'Test NDC', 0), ('b', 'Other', 1)");
  writer.close();
  const database = openDatabase(path);
  databases.push(database);
  return [{ name: "todo_list_state", database }];
}

describe("SQLite NDC connector", () => {
  test("advertises row queries and local relationships", () => {
    expect(capabilities).toEqual({
      version: "0.2.4",
      capabilities: { query: {}, mutation: {}, relationships: {} },
    });
  });

  test("describes and reads an allow-listed collection", async () => {
    const collections = fixture();
    expect(await schema(collections)).toMatchObject({
      scalar_types: {
        text: { comparison_operators: { _eq: { type: "equal" } } },
      },
      collections: [{
        name: "todo_list_state",
        type: "todo_list_state",
        uniqueness_constraints: { uuid: { unique_columns: ["uuid"] } },
      }],
    });
    expect(await query(collections, {
      collection: "todo_list_state",
      arguments: {},
      collection_relationships: {},
      query: {
        fields: {
          id: { type: "column", column: "uuid", arguments: {} },
          title: { type: "column", column: "title", arguments: {} },
        },
      },
    })).toEqual([{ rows: [
      { id: "a", title: "Test NDC" },
      { id: "b", title: "Other" },
    ] }]);
  });

  test("selects one row through a parameterized uuid equality predicate", async () => {
    const collections = fixture();

    expect(await query(collections, {
      collection: "todo_list_state",
      arguments: {},
      collection_relationships: {},
      query: {
        fields: {
          uuid: { type: "column", column: "uuid", arguments: {} },
          title: { type: "column", column: "title", arguments: {} },
        },
        predicate: {
          type: "binary_comparison_operator",
          column: { type: "column", name: "uuid", path: [] },
          operator: "_eq",
          value: { type: "scalar", value: "b" },
        },
        limit: 1,
      },
    })).toEqual([{ rows: [{ uuid: "b", title: "Other" }] }]);
  });

  test("rejects undeclared tables and columns", async () => {
    const collections = fixture();
    await expect(query(collections, {
      collection: "todo_list_state",
      query: { fields: { secret: { type: "column", column: "sqlite_master" } } },
    })).rejects.toThrow("Unsupported field");
  });
});

test("decodes declared JSON arrays and leaves ordinary text intact", async () => {
  const path = join(mkdtempSync(join(tmpdir(), "datapath-sqlite-arrays-")), "test.sqlite");
  const writer = new Database(path);
  writer.exec("CREATE TABLE rows (id INTEGER, matches TEXT, plain TEXT)");
  const insert = writer.prepare("INSERT INTO rows VALUES (?, ?, ?)");
  insert.run(1, '[{"rule_id":"shell"}]', '[]');
  insert.run(2, '[]', '[]');
  insert.run(3, null, '[]');
  writer.close();
  const database = openDatabase(path);
  databases.push(database);
  const collection = { name: "rows", database, jsonArrayColumns: ["matches"] };
  const read = () => query([collection], {
    collection: "rows",
    query: {
      fields: {
        rules: { type: "column", column: "matches" },
        plain: { type: "column", column: "plain" },
      },
      order_by: { elements: [{ order_direction: "asc", target: { type: "column", name: "id" } }] },
    },
  });
  expect(await read()).toEqual([{ rows: [
    { rules: [{ rule_id: "shell" }], plain: "[]" },
    { rules: [], plain: "[]" },
    { rules: null, plain: "[]" },
  ] }]);
  expect(await schema([collection])).toMatchObject({
    object_types: { rows: { fields: { matches: { type: {
      type: "nullable", underlying_type: { type: "array", element_type: { type: "named", name: "json" } },
    } } } } },
  });
  const update = new Database(path);
  update.prepare("UPDATE rows SET matches = ? WHERE id = 1").run('{"unexpected":true}');
  update.close();
  await expect(read()).rejects.toThrow("Expected JSON array in rows.matches");
});

test("exposes group identifiers as a typed string list", async () => {
  const path = join(mkdtempSync(join(tmpdir(), "datapath-sqlite-group-ids-")), "test.sqlite");
  const writer = new Database(path);
  writer.exec("CREATE TABLE groups (ids TEXT NOT NULL)");
  const insert = writer.prepare("INSERT INTO groups VALUES (?)");
  insert.run('["transport","fuel"]');
  insert.run('[]');
  const database = openDatabase(path);
  databases.push(database);
  const collection = { name: "groups", database, jsonArrayColumns: { ids: "text" as const } };
  const request = { collection: collection.name, query: {
    fields: { ids: { type: "column", column: "ids" } },
  } };
  try {
    expect(await schema([collection])).toMatchObject({
      object_types: { groups: { fields: { ids: { type: {
        type: "array", element_type: { type: "named", name: "text" },
      } } } } },
    });
    expect(await query([collection], request)).toEqual([{ rows: [
      { ids: ["transport", "fuel"] }, { ids: [] },
    ] }]);
    insert.run('[42]');
    await expect(query([collection], request)).rejects.toThrow("Expected string elements in groups.ids");
  } finally {
    writer.close();
  }
});

test("combines Hasura equality filters and validates each operand", async () => {
  const collections = fixture();
  const equal = (name: string, value: string | number) => ({
    type: "binary_comparison_operator", operator: "_eq",
    column: { type: "column", name, path: [] }, value: { type: "scalar", value },
  });
  const read = (...expressions: unknown[]) => query(collections, {
    collection: "todo_list_state",
    query: {
      fields: { id: { type: "column", column: "uuid" } },
      predicate: { type: "and", expressions },
    },
  });
  expect(await read(equal("uuid", "b"), equal("done", 1))).toEqual([{ rows: [{ id: "b" }] }]);
  expect(await read(equal("uuid", "b"), equal("done", 0))).toEqual([{ rows: [] }]);
  await expect(read(equal("uuid", "b"), equal("missing", 0))).rejects.toThrow();
});

test("serves only collections declared in the resource Hasura link", async () => {
  const { prepareResources } = await import("./server.js");
  const path = mkdtempSync(join(tmpdir(), "datapath-collections-"));
  const writer = new Database(join(path, "file.sqlite"));
  writer.exec("create table visible(id text); create table private_events(id text)");
  writer.close();
  const runtime = prepareResources({ test: {
    resourceId: basename(path), storage: { driver: "sqlite", path: "file.sqlite" },
    collections: [{ name: "visible" }],
  } }, join(path, ".."));
  try {
    expect([...runtime.resources.get(basename(path))!.keys()]).toEqual(["visible"]);
  } finally {
    await runtime.close();
  }
});

test("returns a batched array relationship grouped by the full row identity", async () => {
  const collections = fixture();
  await expect(query(collections, {
    collection: "todo_list_state",
    collection_relationships: {
      row_cells: {
        relationship_type: "array", arguments: {}, target_collection: "todo_list_state",
        column_mapping: { uuid: ["uuid"], done: ["done"] },
      },
    },
    query: {
      fields: {
        id: { type: "column", column: "uuid" },
        row_cells: {
          type: "relationship", relationship: "row_cells", arguments: {},
          query: { fields: { title: { type: "column", column: "title" } } },
        },
      },
    },
  })).resolves.toEqual([{ rows: [
    { id: "a", row_cells: { rows: [{ title: "Test NDC" }] } },
    { id: "b", row_cells: { rows: [{ title: "Other" }] } },
  ] }]);
});
