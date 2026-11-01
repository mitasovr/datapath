// @vitest-environment happy-dom

import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

function resource(resultSelector = ["data", "todo"]): CompiledResource {
  return {
    id: "todos",
    queries: {
      todo_by_id: {
        id: "todo_by_id",
        document: "query TodoById($todoId: String!) { todo(uuid: $todoId) { title } }",
      },
    },
    visualizations: {},
    interface: { root: "query", elements: {} },
    interfaces: {
      details: {
        root: "query",
        elements: {
          query: {
            type: "Query",
            props: {
              queryId: "todo_by_id",
              endpoint: "/graphql",
              variables: { todoId: { $context: ["parameters", "todoId"] } },
              resultSelector,
              as: "todo",
            },
            children: ["title"],
          },
          title: {
            type: "Text",
            props: { value: { $context: ["todo", "title"] } },
            children: [],
          },
        },
      },
    },
    routes: {
      version: 1,
      root: { id: "details", path: "todos/:todoId", interface: "details" },
    },
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

test("publishes the selected GraphQL value under the declared context alias", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { todo: { title: "Buy milk" } } }),
  } as Response)));
  window.history.replaceState(null, "", "/todos/task%201");

  render(<ResourceRenderer resource={resource()} />);

  expect(await screen.findByText("Buy milk")).toBeTruthy();
  const request = vi.mocked(fetch).mock.calls[0]?.[1];
  expect(JSON.parse(String(request?.body)).variables).toEqual({ todoId: "task 1" });
});

test("renders a not-found state for a null selected value", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { todo: null } }),
  } as Response)));
  window.history.replaceState(null, "", "/todos/missing");

  render(<ResourceRenderer resource={resource()} />);

  expect(await screen.findByText("Record not found.")).toBeTruthy();
});

test("reports a resultSelector that does not exist", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { todo: { title: "Buy milk" } } }),
  } as Response)));
  window.history.replaceState(null, "", "/todos/task-1");

  render(<ResourceRenderer resource={resource(["data", "missing"])} />);

  expect((await screen.findByRole("alert")).textContent).toContain("data.missing");
});
