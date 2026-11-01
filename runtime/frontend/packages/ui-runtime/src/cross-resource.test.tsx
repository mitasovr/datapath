// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";
import { ActionDispatcher } from "./actions.js";
import { createNavigateActionHandler } from "./navigate.js";
import {
  composeResourceRoutes,
  createBrowserRouterAdapter,
  matchRouteTree,
  type RuntimeRouteNode,
} from "./router.js";

const card = (title: string) => ({
  root: "card",
  elements: {
    card: { type: "Card", props: { title }, children: [] },
  },
});

function resources(twoMounts = false): Record<string, CompiledResource> {
  const todos: CompiledResource = {
    id: "todos",
    queries: { items: { id: "items", document: "query TodosQuery { todos { uuid title } }" } },
    visualizations: {},
    routeExports: { todoDetails: "details" },
    routes: {
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [
          { id: "list", index: true, interface: "list" },
          { id: "details", path: ":todoId", interface: "details" },
        ],
      },
    },
    interface: card("Todos fallback"),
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
              queryId: "items",
              endpoint: "/graphql",
              resultPath: ["data", "todos"],
              columns: [{ field: "title", label: "Title" }],
              rowAction: {
                type: "navigate",
                to: {
                  route: "details",
                  params: {
                    workspaceId: { $context: ["parameters", "workspaceId"] },
                    todoId: { $context: ["row", "uuid"] },
                  },
                  search: { resource: { $context: ["resource", "id"] } },
                },
              },
            },
            children: [],
          },
        },
      },
      details: card("Mounted todo details"),
    },
  };
  const mountChildren: Array<Record<string, unknown>> = [{
    id: "primaryTodos",
    path: "workspaces/:workspaceId/todos",
    mount: { dependency: "todos" },
  }];
  if (twoMounts) {
    mountChildren.push({
      id: "secondaryTodos",
      path: "archive/:workspaceId/todos",
      mount: { dependency: "todos" },
    });
  }
  const shell: CompiledResource = {
    id: "shell",
    queries: { items: { id: "items", document: "query ShellQuery { shellItems { id } }" } },
    visualizations: {},
    dependencies: { todos: "todos" },
    routes: {
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: mountChildren as never,
      },
    },
    interface: card("Shell fallback"),
    interfaces: {
      layout: {
        root: "main",
        elements: {
          main: { type: "Main", props: {}, children: ["open", "outlet"] },
          open: {
            type: "NavigationItem",
            props: {
              label: "Open mounted todo",
              action: {
                type: "navigate",
                to: {
                  dependency: "todos",
                  route: "todoDetails",
                  params: { workspaceId: "workspace 1", todoId: "task/1" },
                },
              },
            },
            children: [],
          },
          outlet: { type: "Outlet", props: {}, children: [] },
        },
      },
    },
  };
  return { shell, todos };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("cross-resource route composition", () => {
  test("matches a direct deep link with inherited parent parameters", () => {
    const catalog = resources();
    const tree = composeResourceRoutes(catalog.shell!, catalog);

    const match = matchRouteTree(tree, "/workspaces/acme/todos/task%201");

    expect(match?.parameters).toEqual({ workspaceId: "acme", todoId: "task 1" });
    expect(match?.routes.map((route) => [
      route.id,
      (route as RuntimeRouteNode).resourceId,
      (route as RuntimeRouteNode).mountPath,
    ])).toEqual([
      ["root", "shell", []],
      ["primaryTodos", "shell", []],
      ["root", "todos", ["primaryTodos"]],
      ["details", "todos", ["primaryTodos"]],
    ]);
  });

  test("uses the mounted resource data and action scopes without leakage", async () => {
    const catalog = resources();
    const requests: string[] = [];
    vi.stubGlobal("fetch", vi.fn((_input: unknown, init?: RequestInit) => {
      requests.push(String(init?.body));
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ data: { todos: [{ uuid: "task/1", title: "Mounted" }] } }),
      } as Response);
    }));
    window.history.replaceState(null, "", "/workspaces/acme/todos");

    render(<ResourceRenderer resource={catalog.shell!} resources={catalog} />);
    const row = (await screen.findByText("Mounted")).closest("tr")!;
    expect(requests[0]).toContain("TodosQuery");
    expect(requests[0]).not.toContain("ShellQuery");

    fireEvent.click(row);

    expect(window.location.pathname).toBe("/workspaces/acme/todos/task%2F1");
    expect(new URLSearchParams(window.location.search).get("resource")).toBe("todos");
    expect(screen.getByRole("heading", { name: "Mounted todo details" })).toBeTruthy();
  });

  test("navigates to a dependency export and requires mount selection when ambiguous", async () => {
    const catalog = resources();
    const tree = composeResourceRoutes(catalog.shell!, catalog);
    const router = createBrowserRouterAdapter(window);
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(tree, router, {
        resource: catalog.shell!,
        resources: catalog,
        mountPath: [],
      }),
    });

    await dispatcher.dispatch({
      type: "navigate",
      to: {
        dependency: "todos",
        route: "todoDetails",
        params: { workspaceId: "acme", todoId: "one" },
      },
    }, {});
    expect(window.location.pathname).toBe("/workspaces/acme/todos/one");

    const ambiguousCatalog = resources(true);
    const ambiguousTree = composeResourceRoutes(ambiguousCatalog.shell!, ambiguousCatalog);
    const ambiguous = new ActionDispatcher({
      navigate: createNavigateActionHandler(ambiguousTree, router, {
        resource: ambiguousCatalog.shell!,
        resources: ambiguousCatalog,
        mountPath: [],
      }),
    });
    await expect(ambiguous.dispatch({
      type: "navigate",
      to: {
        dependency: "todos",
        route: "todoDetails",
        params: { workspaceId: "acme", todoId: "two" },
      },
    }, {})).rejects.toThrow("multiple mounts");

    await ambiguous.dispatch({
      type: "navigate",
      to: {
        dependency: "todos",
        mount: "secondaryTodos",
        route: "todoDetails",
        params: { workspaceId: "acme", todoId: "two" },
      },
    }, {});
    expect(window.location.pathname).toBe("/archive/acme/todos/two");
  });
});
