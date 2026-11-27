// @vitest-environment happy-dom
import React from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const directory = resolve(process.cwd(), "../../examples/ui-vega/.datapath/resources/todos");
const read = (file: string) => readFileSync(resolve(directory, file), "utf8");
const readJson = (file: string) => JSON.parse(read(file));

function resource(): CompiledResource {
  const index = readJson("index.json");
  const interfaces = Object.fromEntries(index.interfaces.map(({ id, file }: { id: string; file: string }) =>
    [id, readJson(file)]));
  const queries = Object.fromEntries(index.queries.map(({ id, file }: { id: string; file: string }) =>
    [id, { id, document: read(file) }]));
  return { id: index.id, interface: interfaces.todos, interfaces, queries, routes: readJson("routes.json") };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

test("declares reader access to all matching field versions, newest first", () => {
  const query = resource().queries.todo_field_history!.document;
  expect(query).toMatch(/where:\s*\{\s*row_id:\s*\{_eq: \$todoId\}\s*,?\s*field:\s*\{_eq: \$field\}\s*\}/);
  expect(query).toMatch(/order_by:\s*\[\{version: desc\}\]/);
  expect(query).not.toMatch(/\blimit\s*:/);

  const subgraph = readJson("hasura/subgraph.json");
  const model = subgraph.objects.find(({ kind, definition }: { kind: string; definition: { name: string } }) =>
    kind === "Model" && definition.name === "todo_field_history").definition;
  expect(model.source.collection).toBe("todo_field_history");
  expect(model.graphql.selectMany.queryRootField).toBe("todo_field_history");
  const permission = subgraph.objects.find(({ kind, definition }: { kind: string; definition: { typeName: string } }) =>
    kind === "TypePermissions" && definition.typeName === "todo_field_history").definition.permissions;
  expect(permission).toContainEqual({ role: "reader", output: { allowedFields: [
    "event_id", "row_id", "field", "version", "value_json", "override", "source", "effective_version", "is_current",
  ] } });
});

test("shows all selected field versions and identifies a pinned null as current", async () => {
  const requests: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    const { query, variables } = JSON.parse(String(init?.body));
    requests.push(variables);
    const data = query.includes("TodoFieldHistory") ? {
      todos__list__todo_field_history: variables.field === "title" ? [
        { event_id: "new", version: "3", value_json: '"Imported"', source: "import", override: null, is_current: 0 },
        { event_id: "pin", version: "2", value_json: "null", source: "user", override: "set", is_current: 1 },
        { event_id: "old", version: "1", value_json: '"Old"', source: "import", override: null, is_current: 0 },
      ] : [
        { event_id: "release", version: "4", value_json: null, source: "user", override: "release", is_current: 0 },
        { event_id: "done-pin", version: "1", value_json: "1", source: "user", override: "set", is_current: 0 },
      ],
    } : query.includes("TodoById")
      ? { todos__list__todo_by_id: { title: "Test todo" } }
      : { todos__list__todo_list: [{ uuid: "todo-123", title: "Test todo", done: 0 }] };
    return { ok: true, json: async () => ({ data }) };
  }));
  render(<ResourceRenderer resource={resource()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Actions for Test todo" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "View details and field history" }));
  fireEvent.click(await screen.findByText("Field history"));
  const field = await screen.findByRole("combobox", { name: "Field" });
  expect((field as HTMLSelectElement).value).toBe("title");
  const imported = await screen.findByText('"Imported"');
  const current = screen.getByText("Current");
  expect(within(current.closest("tr")!).getByText("null")).toBeTruthy();
  expect(current.closest("tr")?.getAttribute("aria-current")).toBe("true");
  expect(imported.closest("tr")?.nextElementSibling).toBe(current.closest("tr"));
  expect(screen.getByText('"Old"')).toBeTruthy();

  fireEvent.change(field, { target: { value: "done" } });
  await screen.findByText("release");
  expect(screen.queryByText("Current")).toBeNull();
  expect(screen.queryByText('"Imported"')).toBeNull();
  expect(requests).toContainEqual({ todoId: "todo-123", field: "done" });
});
