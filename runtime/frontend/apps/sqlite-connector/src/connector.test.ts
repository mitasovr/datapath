import { afterEach, describe, expect, test } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import Database from "better-sqlite3";
import { capabilities, openDatabase, query, schema, type Collection } from "./connector.js";

const databases: Array<ReturnType<typeof openDatabase>> = [];

afterEach(async () => {
  await Promise.all(databases.splice(0).map((database) => database.destroy()));
});

function fixture(): Collection[] {
  const path = join(mkdtempSync(join(tmpdir(), "datapath-sqlite-connector-")), "todos.sqlite");
  const writer = new Database(path);
  writer.exec("create table todo_list_state (uuid text not null, title text, done integer not null); insert into todo_list_state values ('a', 'Test NDC', 0)");
  writer.close();
  const database = openDatabase(path);
  databases.push(database);
  return [{ name: "todo_list_state", database }];
}

describe("SQLite NDC connector", () => {
  test("advertises only core row queries", () => {
    expect(capabilities).toEqual({
      version: "0.2.4",
      capabilities: { query: {}, mutation: {}, relationships: null },
    });
  });

  test("describes and reads an allow-listed collection", async () => {
    const collections = fixture();
    expect(await schema(collections)).toMatchObject({
      collections: [{ name: "todo_list_state", type: "todo_list_state" }],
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
    })).toEqual([{ rows: [{ id: "a", title: "Test NDC" }] }]);
  });

  test("rejects undeclared tables and columns", async () => {
    const collections = fixture();
    await expect(query(collections, {
      collection: "todo_list_state",
      query: { fields: { secret: { type: "column", column: "sqlite_master" } } },
    })).rejects.toThrow("Unsupported field");
  });
});
