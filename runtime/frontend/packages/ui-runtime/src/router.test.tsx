// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React, { useSyncExternalStore } from "react";
import type { RouteTree } from "@datapath/contracts";
import {
  createBrowserRouterAdapter,
  matchRouteTree,
  type RouterAdapter,
} from "./router.js";

function LocationProbe({ router }: { router: RouterAdapter }) {
  const location = useSyncExternalStore(
    router.subscribe,
    router.getLocation,
    router.getLocation,
  );
  return <div data-testid="location">{location.pathname}{location.search}{location.hash}</div>;
}

const routes: RouteTree = {
  version: 1,
  root: {
    id: "root",
    children: [
      { id: "home", index: true },
      { id: "new", path: "todos/new" },
      { id: "details", path: "todos/:todoId" },
      {
        id: "settings",
        path: "settings",
        children: [
          { id: "settingsIndex", index: true },
          { id: "profile", path: "profile" },
        ],
      },
    ],
  },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("matchRouteTree", () => {
  test.each([
    ["/", ["root", "home"], {}],
    ["/todos/new", ["root", "new"], {}],
    ["/todos/task%201", ["root", "details"], { todoId: "task 1" }],
    ["/settings", ["root", "settings", "settingsIndex"], {}],
    ["/settings/profile/", ["root", "settings", "profile"], {}],
  ])("matches %s", (pathname, routeIds, parameters) => {
    const match = matchRouteTree(routes, pathname);

    expect(match?.routes.map((route) => route.id)).toEqual(routeIds);
    expect(match?.parameters).toEqual(parameters);
  });

  test("prefers a static route over a dynamic sibling and reports not found", () => {
    expect(matchRouteTree(routes, "/todos/new")?.routes.at(-1)?.id).toBe("new");
    expect(matchRouteTree(routes, "/missing")).toBeNull();
  });
});

describe("ResourceRenderer routing", () => {
  test("publishes search-only and hash-only browser location changes", () => {
    window.history.replaceState(null, "", "/todos/1?view=compact#summary");
    const router = createBrowserRouterAdapter(window);
    render(<LocationProbe router={router} />);

    expect(screen.getByTestId("location").textContent).toBe(
      "/todos/1?view=compact#summary",
    );

    window.history.pushState(null, "", "/todos/1?view=full#summary");
    fireEvent.popState(window);
    expect(screen.getByTestId("location").textContent).toBe(
      "/todos/1?view=full#summary",
    );

    window.history.pushState(null, "", "/todos/1?view=full#details");
    fireEvent(window, new Event("hashchange"));
    expect(screen.getByTestId("location").textContent).toBe(
      "/todos/1?view=full#details",
    );
  });

  test("returns the same location snapshot while the URL is unchanged", () => {
    window.history.replaceState(null, "", "/todos/1?view=full#details");
    const router = createBrowserRouterAdapter(window);

    expect(router.getLocation()).toBe(router.getLocation());
  });

  test("publishes history changes made by an external location producer", () => {
    window.history.replaceState(null, "", "/todos/1?view=compact#summary");
    const router = createBrowserRouterAdapter(window);
    const listener = vi.fn();
    router.subscribe(listener);

    window.history.pushState(null, "", "/todos/1?view=full#details");
    router.notifyLocationChange();

    expect(listener).toHaveBeenCalledOnce();
    expect(router.getLocation()).toEqual({
      pathname: "/todos/1",
      search: "?view=full",
      hash: "#details",
    });
  });
});
