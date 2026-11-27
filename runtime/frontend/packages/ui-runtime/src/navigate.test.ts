// @vitest-environment happy-dom

import { describe, expect, test, vi } from "vitest";
import type { RouteTree } from "@datapath/contracts";
import { ActionDispatcher } from "./actions.js";
import {
  createNavigateActionHandler,
  NavigationError,
} from "./navigate.js";
import { createBrowserRouterAdapter, type RouterAdapter } from "./router.js";

const routes: RouteTree = {
  version: 1,
  root: {
    id: "root",
    interface: "layout",
    search: { column: { type: "array", items: { type: "string" } } },
    children: [
      { id: "home", index: true, interface: "home" },
      { id: "todos", path: "todos", interface: "todos" },
      { id: "new", path: "todos/new", interface: "newTodo" },
      { id: "details", path: "todos/:todoId", interface: "details" },
    ],
  },
};

function routerSpy() {
  const navigate = vi.fn<RouterAdapter["navigate"]>();
  const router: RouterAdapter = {
    getLocation: () => ({ pathname: "/", search: "", hash: "" }),
    subscribe: () => () => undefined,
    notifyLocationChange: vi.fn(),
    navigate,
  };
  return { navigate, router };
}

function routerSpyAt(search: string, hash = "") {
  const result = routerSpy();
  result.router.getLocation = () => ({ pathname: "/", search, hash });
  return result;
}

describe("createNavigateActionHandler", () => {
  test.each([
    ["home", {}, "/"],
    ["todos", {}, "/todos"],
    ["details", { todoId: "task 1/2" }, "/todos/task%201%2F2"],
  ])("builds the URL for route %s", async (route, params, expected) => {
    const { navigate, router } = routerSpy();
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(routes, router),
    });

    await dispatcher.dispatch({
      type: "navigate",
      to: { route, params },
    }, {});

    expect(navigate).toHaveBeenCalledWith(expected, "push");
  });

  test("materializes references and serializes search values deterministically", async () => {
    const { navigate, router } = routerSpy();
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(routes, router),
    });

    await dispatcher.dispatch({
      type: "navigate",
      to: {
        route: "details",
        params: { todoId: { $context: ["row", "uuid"] } },
        search: {
          tags: ["open", "late"],
          query: "hello world",
          page: 2,
          empty: null,
          filters: { z: true, a: "first" },
        },
        history: "replace",
        hash: "edit form",
      },
    }, { row: { uuid: "task/1" } });

    expect(navigate).toHaveBeenCalledWith(
      "/todos/task%2F1?empty=&filters=%7B%22a%22%3A%22first%22%2C%22z%22%3Atrue%7D&page=2&query=hello+world&tags=%5B%22open%22%2C%22late%22%5D#edit%20form",
      "replace",
    );
  });

  test.each([
    [[], []],
    [["id", "[]"], ["id", "[]"]],
  ])("writes declared array search values as repeated query parameters (%j)", async (column, expected) => {
    const { navigate, router } = routerSpyAt("?column=previous&column=other&foreign=keep");
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(routes, router),
    });

    await dispatcher.dispatch({ type: "navigate", to: { route: "todos", search: { column } } }, {});

    const [url] = navigate.mock.calls[0]!;
    const search = new URL(url, "http://localhost").searchParams;
    expect(search.getAll("column")).toEqual(expected);
    expect(search.get("foreign")).toBe("keep");
  });

  test.each([
    [{ type: "navigate", to: { route: "missing" } }, "Unknown route"],
    [{ type: "navigate", to: { route: "details", params: {} } }, "Missing path parameter"],
    [{ type: "navigate", to: { route: "home", params: { extra: "1" } } }, "Unexpected path parameter"],
    [{ type: "navigate", to: { route: "details", params: { todoId: "new" } } }, "does not resolve"],
  ])("rejects invalid navigation without changing history", async (action, message) => {
    const { navigate, router } = routerSpy();
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(routes, router),
    });

    await expect(dispatcher.dispatch(action, {})).rejects.toThrow(message);
    expect(navigate).not.toHaveBeenCalled();
  });

  test("rejects a malformed materialized navigate action", async () => {
    const { router } = routerSpy();
    const handler = createNavigateActionHandler(routes, router);

    await expect(handler({ type: "navigate", to: null }))
      .rejects.toBeInstanceOf(NavigationError);
  });

  test("navigates to another project resource without exposing its prefix", async () => {
    const { router } = routerSpyAt("?foreign=one&foreign=two&interval=1h", "#summary");
    const navigateResource = vi.fn();
    const dashboard = {
      id: "dashboard", interface: {}, interfaces: {}, queries: {}, routes,
    };
    const todos = {
      id: "todos", interface: {}, interfaces: {}, queries: {}, routes,
    };
    const dispatcher = new ActionDispatcher({
      navigate: createNavigateActionHandler(routes, router, {
        resource: dashboard,
        resources: { dashboard, todos },
        navigateResource,
      }),
    });

    await dispatcher.dispatch({
      type: "navigate",
      to: { resource: "todos", route: "details", params: { todoId: "task 1" } },
    }, {});

    expect(navigateResource).toHaveBeenCalledWith(
      "todos",
      "/todos/task%201?foreign=one&foreign=two&interval=1h#summary",
      "push",
    );

    await expect(dispatcher.dispatch({
      type: "navigate",
      to: { resource: "missing" },
    }, {})).rejects.toThrow("Unknown resource");
    expect(navigateResource).toHaveBeenCalledTimes(1);
  });
});

describe("createBrowserRouterAdapter navigation", () => {
  test("pushes or replaces history and notifies subscribers", () => {
    window.history.replaceState(null, "", "/");
    const router = createBrowserRouterAdapter(window);
    const listener = vi.fn();
    const unsubscribe = router.subscribe(listener);

    router.navigate("/todos/1?view=full", "push");
    expect(window.location.pathname).toBe("/todos/1");
    expect(window.location.search).toBe("?view=full");
    expect(router.getLocation()).toEqual({
      pathname: "/todos/1",
      search: "?view=full",
      hash: "",
    });
    expect(listener).toHaveBeenCalledOnce();

    router.navigate("/todos/2", "replace");
    expect(window.location.pathname).toBe("/todos/2");
    expect(listener).toHaveBeenCalledTimes(2);

    unsubscribe();
    router.navigate("/", "replace");
    expect(listener).toHaveBeenCalledTimes(2);
  });
});
