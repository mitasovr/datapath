import { afterEach, describe, expect, test } from "vitest";
import { existsSync, mkdtempSync, readFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AddressInfo } from "node:net";
import Database from "better-sqlite3";
import ExcelJS from "exceljs";
import { startServer, type DataTypeRegistry } from "./server.js";

const servers: ReturnType<typeof startServer>[] = [];

const schema = {
  type: "object",
  additionalProperties: false,
  required: ["type", "field", "value"],
  properties: {
    type: { const: "todo_action" },
    task_uuid: { type: "string", format: "uuid" },
    field: { enum: ["title", "done", "deleted"] },
    value: { type: ["string", "null"] },
  },
  oneOf: [
    {
      properties: {
        field: { const: "title" },
        value: { type: "string", minLength: 1 },
      },
      not: { required: ["task_uuid"] },
    },
    {
      required: ["task_uuid"],
      properties: {
        field: { const: "done" },
        value: { enum: ["1", null] },
      },
    },
  ],
};

const currentTodosView = `
  select
    coalesce(task_uuid, uuid) as uuid,
    max(case when field = 'title' then value end) as title
  from todo_list
  group by coalesce(task_uuid, uuid)
`;

function registry(): DataTypeRegistry {
  return {
    todo_action: {
      type: "todo_action",
      table: "todo_list",
      resourceId: "todos",
      storage: {
        driver: "sqlite",
        path: "todos.sqlite",
        views: [{ name: "todo_list_state", query: currentTodosView }],
      },
      schema,
    },
  };
}

function bankImportRegistry(): DataTypeRegistry {
  return {
    bank_statement_import: {
      type: "bank_statement_import",
      table: "bank_statement_imports",
      resourceId: "banking",
      storage: { driver: "sqlite", path: "banking.sqlite" },
      schema: {
        type: "object",
        additionalProperties: false,
        required: ["type", "tables"],
        properties: {
          type: { const: "bank_statement_import" },
          tables: {
            type: "array",
            minItems: 1,
            items: {
              type: "object",
              additionalProperties: false,
              required: ["name", "columns", "rows", "source"],
              properties: {
                name: { type: "string", minLength: 1 },
                columns: {
                  type: "array",
                  minItems: 1,
                  items: { type: "string" },
                },
                rows: {
                  type: "array",
                  items: {
                    type: "array",
                    items: { type: ["string", "number", "boolean", "null"] },
                  },
                },
                source: {
                  type: "object",
                  additionalProperties: false,
                  required: ["fileName", "storedAs", "mediaType"],
                  properties: {
                    fileName: { type: "string" },
                    storedAs: { type: "string" },
                    mediaType: { type: "string" },
                  },
                },
              },
            },
          },
        },
      },
    },
  };
}

function crossStorageRegistry(): DataTypeRegistry {
  return {
    ...registry(),
    audit_action: {
      type: "audit_action",
      table: "audit_log",
      resourceId: "audit",
      storage: { driver: "sqlite", path: "audit.sqlite" },
      schema: {
        type: "object",
        additionalProperties: false,
        required: ["type", "message"],
        properties: {
          type: { const: "audit_action" },
          message: { type: "string", minLength: 1 },
        },
      },
    },
  };
}

async function xlsxFixture() {
  const workbook = new ExcelJS.Workbook();
  workbook.addWorksheet("Transactions").addRows([
    [],
    [null, null],
    [null, null, "Date", "Description", "Amount"],
    [null, null, "2026-10-20", "Coffee", -4.5],
  ]);
  workbook.addWorksheet("Account").addRows([
    ["Field", "Value"],
    ["Currency", "EUR"],
  ]);
  return Buffer.from(await workbook.xlsx.writeBuffer());
}

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve, reject) => {
    if (!server.listening) {
      resolve();
      return;
    }
    server.close((error) => error ? reject(error) : resolve());
  })));
});

describe("form API", () => {
  test("validates and persists a form payload", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", registry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "todo_action", field: "title", value: "Write tests" }),
    });

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({
      type: "todo_action",
      field: "title",
      value: "Write tests",
    });

    const database = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    expect(database.prepare("select count(*) as count from todo_list").get()).toEqual({ count: 1 });
    expect(database.prepare("select uuid, title from todo_list_state").get()).toMatchObject({
      uuid: expect.stringMatching(/^[0-9a-f-]{36}$/),
      title: "Write tests",
    });
    database.close();
  });

  test("validates and persists a JSON entity batch in request order", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", registry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    const payload = [
      { type: "todo_action", field: "title", value: "First" },
      { type: "todo_action", field: "title", value: "Second" },
    ];

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    expect(response.status).toBe(200);
    const persisted = await response.json() as Array<Record<string, unknown>>;
    expect(persisted).toHaveLength(2);
    expect(persisted.map(({ value }) => value)).toEqual(["First", "Second"]);
    for (const [index, entity] of persisted.entries()) {
      expect(entity).toMatchObject(payload[index]!);
      expect(entity.uuid).toEqual(expect.stringMatching(/^[0-9a-f-]{36}$/));
      expect(entity.created_at).toEqual(expect.stringMatching(/^\d{4}-\d{2}-\d{2}T/));
    }
    const database = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    expect(database.prepare("select value from todo_list order by rowid").pluck().all()).toEqual(["First", "Second"]);
    database.close();
  });

  test("rejects a batch spanning SQLite storage instances before writing", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", crossStorageRegistry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify([
        { type: "todo_action", field: "title", value: "Must not persist" },
        { type: "audit_action", message: "Different storage" },
      ]),
    });

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({ error: "Form batch must use one storage transaction" });
    const todos = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    const audit = new Database(join(storageRoot, "audit", "audit.sqlite"), { readonly: true });
    expect(todos.prepare("select count(*) from todo_list").pluck().get()).toBe(0);
    expect(audit.prepare("select count(*) from audit_log").pluck().get()).toBe(0);
    todos.close();
    audit.close();
  });

  test("rejects an invalid batch entity with its index and writes nothing", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", registry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify([
        { type: "todo_action", field: "title", value: "Valid" },
        { type: "todo_action", field: "title", value: "" },
      ]),
    });

    expect(response.status).toBe(422);
    expect(await response.json()).toMatchObject({ error: "Form validation failed", index: 1 });
    const database = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    expect(database.prepare("select count(*) from todo_list").pluck().get()).toBe(0);
    database.close();
  });

  test("rolls back every batch insert when storage rejects one entity", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", registry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    expect((await fetch(`http://127.0.0.1:${port}/healthz`)).status).toBe(200);
    const databasePath = join(storageRoot, "todos", "todos.sqlite");
    const setup = new Database(databasePath);
    setup.exec(`
      create trigger reject_forced_value
      before insert on todo_list
      when new.value = 'Force storage failure'
      begin
        select raise(abort, 'forced storage failure');
      end
    `);
    setup.close();

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify([
        { type: "todo_action", field: "title", value: "Would otherwise persist" },
        { type: "todo_action", field: "title", value: "Force storage failure" },
      ]),
    });

    expect(response.status).toBe(500);
    const database = new Database(databasePath, { readonly: true });
    expect(database.prepare("select count(*) from todo_list").pluck().get()).toBe(0);
    database.close();
  });

  test("rejects an empty JSON batch", async () => {
    const server = startServer(0, "127.0.0.1", registry(), mkdtempSync(join(tmpdir(), "datapath-form-api-")));
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "[]",
    });

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({ error: "Form payload array must not be empty" });
  });

  test("persists long text values without truncation", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", registry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    const value = Array.from(
      { length: 1_024 },
      (_, index) => `Planning paragraph ${index}: preserve the complete task context.`,
    ).join("\n");

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "todo_action", field: "title", value }),
    });

    expect(response.status).toBe(200);
    const database = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    expect(database.prepare("select value from todo_list").pluck().get()).toBe(value);
    database.close();
  });

  test("rejects a payload that does not match its registered schema", async () => {
    const server = startServer(0, "127.0.0.1", registry(), mkdtempSync(join(tmpdir(), "datapath-form-api-")));
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "todo_action", field: "title", value: "" }),
    });

    expect(response.status).toBe(422);
    expect(await response.json()).toMatchObject({ error: "Form validation failed" });
  });

  test("returns 400 for malformed JSON", async () => {
    const server = startServer(0, "127.0.0.1", registry(), mkdtempSync(join(tmpdir(), "datapath-form-api-")));
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{",
    });

    expect(response.status).toBe(400);
  });

  test("returns 500 when storage initialization fails", async () => {
    const brokenRegistry = registry();
    brokenRegistry.todo_action!.storage.views = [{
      name: "todo_list_state",
      query: "select from invalid sql",
    }];
    const server = startServer(0, "127.0.0.1", brokenRegistry, mkdtempSync(join(tmpdir(), "datapath-form-api-")));
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "todo_action", field: "title", value: "Will fail" }),
    });

    expect(response.status).toBe(500);
  });

  test("parses XLSX files, stores originals, validates transformed fields, and persists them", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", bankImportRegistry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    const contents = await xlsxFixture();
    const body = new FormData();
    body.append("type", "bank_statement_import");
    body.append("tables", new Blob([contents], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }), "statement.xlsx");

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, { method: "POST", body });

    expect(response.status).toBe(200);
    const transformed = await response.json() as Record<string, unknown>;
    expect(transformed.type).toBe("bank_statement_import");
    expect(transformed.tables).toEqual([
      {
        name: "Transactions",
        columns: ["Date", "Description", "Amount"],
        rows: [["2026-10-20", "Coffee", -4.5]],
        source: expect.objectContaining({ fileName: "statement.xlsx" }),
      },
      {
        name: "Account",
        columns: ["Field", "Value"],
        rows: [["Currency", "EUR"]],
        source: expect.objectContaining({ fileName: "statement.xlsx" }),
      },
    ]);

    const uploads = readdirSync(join(storageRoot, "banking", "uploads"));
    expect(uploads).toHaveLength(1);
    expect(readFileSync(join(storageRoot, "banking", "uploads", uploads[0]!))).toEqual(contents);

    const database = new Database(join(storageRoot, "banking", "banking.sqlite"), { readonly: true });
    const stored = database.prepare("select tables from bank_statement_imports").get() as { tables: string };
    expect(JSON.parse(stored.tables)).toEqual(transformed.tables);
    database.close();
  });

  test("returns 400 when no file parser supports an uploaded file", async () => {
    const server = startServer(0, "127.0.0.1", bankImportRegistry(), mkdtempSync(join(tmpdir(), "datapath-form-api-")));
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    const body = new FormData();
    body.append("type", "bank_statement_import");
    body.append("tables", new Blob(["not a spreadsheet"], { type: "application/pdf" }), "statement.pdf");

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, { method: "POST", body });

    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ error: "No parser is available for file: statement.pdf" });
  });

  test("does not store files when the transformed payload fails validation", async () => {
    const storageRoot = mkdtempSync(join(tmpdir(), "datapath-form-api-"));
    const server = startServer(0, "127.0.0.1", bankImportRegistry(), storageRoot);
    servers.push(server);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const port = (server.address() as AddressInfo).port;
    const body = new FormData();
    body.append("type", "bank_statement_import");
    body.append("unexpected", new Blob([await xlsxFixture()]), "statement.xlsx");

    const response = await fetch(`http://127.0.0.1:${port}/api/forms`, { method: "POST", body });

    expect(response.status).toBe(422);
    expect(await response.json()).toMatchObject({ error: "Form validation failed" });
    expect(existsSync(join(storageRoot, "banking", "uploads"))).toBe(false);
  });

});
