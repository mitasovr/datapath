// @vitest-environment happy-dom

import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

test("reacts to typed search context changes without changing the pathname", async () => {
  const fetchMock = vi.fn((request: RequestInfo | URL, init?: RequestInit) => {
    const variables = JSON.parse(String(init?.body)).variables;
    return Promise.resolve({
      ok: true,
      json: () => Promise.resolve({
        data: { todo: { title: `${variables.todoId}:${variables.interval}` } },
      }),
    } as Response);
  });
  vi.stubGlobal("fetch", fetchMock);
  const routed = resource();
  routed.routes!.root.search = {
    interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
    view: { type: "enum", values: ["list", "grid"], default: "list" },
  };
  const query = routed.interfaces!.details!.elements.query!;
  query.props.parameterBindings = { interval: "interval" };
  window.history.replaceState(null, "", "/todos/task-1?interval=1h");

  render(<ResourceRenderer resource={routed} />);
  expect(await screen.findByText("task-1:1h")).toBeTruthy();

  window.history.pushState(null, "", "/todos/task-1?interval=1h&view=grid");
  fireEvent.popState(window);
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

  window.history.pushState(null, "", "/todos/task-1?interval=24h");
  fireEvent.popState(window);

  expect(await screen.findByText("task-1:24h")).toBeTruthy();
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

  window.history.pushState(null, "", "/todos/task-1?interval=24h#details");
  fireEvent(window, new Event("hashchange"));
  expect(fetchMock).toHaveBeenCalledTimes(2);
});

test("passes repeated page parameters without converting their native value", async () => {
  const fetchMock = vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { todo: { title: "Tagged" } } }),
  } as Response));
  vi.stubGlobal("fetch", fetchMock);
  const routed = resource();
  routed.routes!.root.search = {
    tags: { type: "array", items: { type: "string" } },
  };
  routed.interfaces!.details!.elements.query!.props.parameterBindings = { tags: "tags" };
  window.history.replaceState(null, "", "/todos/task-1?tags=backend&tags=urgent");

  render(<ResourceRenderer resource={routed} />);

  expect(await screen.findByText("Tagged")).toBeTruthy();
  const request = fetchMock.mock.calls[0]?.[1] as RequestInit;
  expect(JSON.parse(String(request.body)).variables.tags).toEqual(["backend", "urgent"]);
});

test("reports an unknown page parameter binding", async () => {
  vi.stubGlobal("fetch", vi.fn());
  const routed = resource();
  routed.interfaces!.details!.elements.query!.props.parameterBindings = { interval: "interval" };
  window.history.replaceState(null, "", "/todos/task-1");

  render(<ResourceRenderer resource={routed} />);

  expect((await screen.findByRole("alert")).textContent).toContain(
    'Unknown page parameter "interval"',
  );
  expect(fetch).not.toHaveBeenCalled();
});

test("does not let an older response replace data for newer parameters", async () => {
  const resolvers: Array<(value: Response) => void> = [];
  const fetchMock = vi.fn(() => new Promise<Response>((resolve) => resolvers.push(resolve)));
  vi.stubGlobal("fetch", fetchMock);
  const routed = resource();
  routed.routes!.root.search = {
    interval: { type: "enum", values: ["1h", "24h"] },
  };
  routed.interfaces!.details!.elements.query!.props.parameterBindings = { interval: "interval" };
  window.history.replaceState(null, "", "/todos/task-1?interval=1h");
  render(<ResourceRenderer resource={routed} />);
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

  window.history.pushState(null, "", "/todos/task-1?interval=24h");
  fireEvent.popState(window);
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  resolvers[1]!({
    ok: true,
    json: () => Promise.resolve({ data: { todo: { title: "Newest" } } }),
  } as Response);
  expect(await screen.findByText("Newest")).toBeTruthy();

  resolvers[0]!({
    ok: true,
    json: () => Promise.resolve({ data: { todo: { title: "Stale" } } }),
  } as Response);
  await Promise.resolve();
  expect(screen.queryByText("Stale")).toBeNull();
  expect(screen.getByText("Newest")).toBeTruthy();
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
