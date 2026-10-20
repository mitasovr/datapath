import { afterEach, describe, expect, test } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AddressInfo } from "node:net";
import Database from "better-sqlite3";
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
    const inserted = await response.json() as Record<string, unknown>;
    expect(inserted).toMatchObject({ task_uuid: null, field: "title", value: "Write tests" });
    expect(inserted.uuid).toMatch(/^[0-9a-f-]{36}$/);
    expect(inserted.created_at).toEqual(expect.any(String));

    const database = new Database(join(storageRoot, "todos", "todos.sqlite"), { readonly: true });
    expect(database.prepare("select count(*) as count from todo_list").get()).toEqual({ count: 1 });
    expect(database.prepare("select uuid, title from todo_list_state").get()).toEqual({
      uuid: inserted.uuid,
      title: "Write tests",
    });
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

});
