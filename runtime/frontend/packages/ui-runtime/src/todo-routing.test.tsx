// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const card = (title: string, outlet = false) => ({
  root: "card",
  elements: {
    card: { type: "Card", props: { title }, children: outlet ? ["outlet"] : [] },
    ...(outlet ? { outlet: { type: "Outlet", props: {}, children: [] } } : {}),
  },
});

function todoCatalog(): Record<string, CompiledResource> {
  const todos: CompiledResource = {
    id: "todos",
    queries: {
      todo_list: {
        id: "todo_list",
        document: "query TodoList { todos__list__todo_list { uuid title done } }",
      },
    },
    visualizations: {},
    routeExports: {
      home: "home",
      newTodo: "newTodo",
      todoDetails: "todoDetails",
      editTodo: "editTodo",
    },
    routes: {
      version: 1,
      root: {
        id: "home",
        path: "todos",
        interface: "layout",
        children: [
          { id: "todoList", index: true, interface: "list" },
          { id: "newTodo", path: "new", interface: "create" },
          {
            id: "todoDetails",
            path: ":todoId",
            interface: "details",
            children: [{ id: "editTodo", path: "edit", interface: "edit" }],
          },
        ],
      },
    },
    interface: card("Todo fallback"),
    interfaces: {
      layout: {
        root: "main",
        elements: {
          main: { type: "Main", props: {}, children: ["outlet"] },
          outlet: { type: "Outlet", props: {}, children: [] },
        },
      },
      list: {
        root: "table",
        elements: {
          table: {
            type: "DataTable",
            props: {
              source: "graphql",
              queryId: "todo_list",
              endpoint: "/graphql",
              resultPath: ["data", "todos__list__todo_list"],
              columns: [{ field: "title", label: "Title" }],
              rowAction: {
                type: "navigate",
                to: {
                  route: "todoDetails",
                  params: { todoId: { $context: ["row", "uuid"] } },
                },
              },
            },
            children: [],
          },
        },
      },
      create: card("Create todo"),
      details: card("Todo details", true),
      edit: card("Edit todo"),
    },
  };
  const dashboard: CompiledResource = {
    id: "dashboard",
    queries: {},
    visualizations: {},
    dependencies: { todos: "todos" },
    routes: {
      version: 1,
      root: {
        id: "dashboardRoot",
        children: [
          { id: "dashboardHome", index: true, interface: "dashboard" },
          { id: "todosMount", mount: { dependency: "todos" } },
        ],
      },
    },
    interface: card("Dashboard fallback"),
    interfaces: {
      dashboard: {
        root: "open",
        elements: {
          open: {
            type: "NavigationItem",
            props: {
              label: "Todo list",
              action: { type: "navigate", to: { dependency: "todos", route: "home" } },
            },
            children: [],
          },
        },
      },
    },
  };
  return { dashboard, todos };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("routed todo resource", () => {
  test.each([
    ["/todos/new", "Create todo"],
    ["/todos/task%201", "Todo details"],
    ["/todos/task%201/edit", "Edit todo"],
  ])("renders a direct deep link for %s", (pathname, heading) => {
    const catalog = todoCatalog();
    window.history.replaceState(null, "", pathname);

    render(<ResourceRenderer resource={catalog.dashboard!} resources={catalog} />);

    expect(screen.getByRole("heading", { name: heading })).toBeTruthy();
  });

  test("navigates from a todo row by resolving row.uuid", async () => {
    const catalog = todoCatalog();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({
        data: { todos__list__todo_list: [{ uuid: "task/1", title: "First todo", done: 0 }] },
      }),
    } as Response)));
    window.history.replaceState(null, "", "/todos");
    render(<ResourceRenderer resource={catalog.dashboard!} resources={catalog} />);

    fireEvent.click((await screen.findByText("First todo")).closest("tr")!);

    expect(window.location.pathname).toBe("/todos/task%2F1");
    expect(screen.getByRole("heading", { name: "Todo details" })).toBeTruthy();
  });

  test("uses the todo home export from the dashboard and preserves Back/Forward updates", async () => {
    const catalog = todoCatalog();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ data: { todos__list__todo_list: [] } }),
    } as Response)));
    render(<ResourceRenderer resource={catalog.dashboard!} resources={catalog} />);

    fireEvent.click(screen.getByRole("button", { name: "Todo list" }));
    expect(window.location.pathname).toBe("/todos");

    window.history.pushState(null, "", "/todos/new");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Create todo" })).toBeTruthy());

    window.history.pushState(null, "", "/todos/missing/extra");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Route not found"));
  });
});
