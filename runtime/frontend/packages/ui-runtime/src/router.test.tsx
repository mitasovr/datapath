// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import type { CompiledResource, RouteTree } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";
import { createBrowserRouterAdapter, matchRouteTree } from "./router.js";

const routes: RouteTree = {
  version: 1,
  root: {
    id: "root",
    interface: "layout",
    children: [
      { id: "home", index: true, interface: "home" },
      { id: "new", path: "todos/new", interface: "newTodo" },
      { id: "details", path: "todos/:todoId", interface: "details" },
      {
        id: "settings",
        path: "settings",
        interface: "settingsLayout",
        children: [
          { id: "settingsIndex", index: true, interface: "settingsIndex" },
          { id: "profile", path: "profile", interface: "profile" },
        ],
      },
    ],
  },
};

const interfaceSpec = (title: string) => ({
  root: "card",
  elements: {
    card: { type: "Card", props: { title }, children: [] },
  },
});

const resource: CompiledResource = {
  id: "todos",
  queries: {},
  visualizations: {},
  routes,
  interface: {
    root: "main",
    elements: {
      main: { type: "Main", props: {}, children: ["draft", "outlet"] },
      draft: {
        type: "TextInput",
        props: { name: "draft", label: "Persistent draft" },
        children: [],
      },
      outlet: { type: "Outlet", props: {}, children: [] },
    },
  },
  interfaces: {
    layout: {
      root: "main",
      elements: {
        main: { type: "Main", props: {}, children: ["draft", "outlet"] },
        draft: {
          type: "TextInput",
          props: { name: "draft", label: "Persistent draft" },
          children: [],
        },
        outlet: { type: "Outlet", props: {}, children: [] },
      },
    },
    home: interfaceSpec("Home"),
    newTodo: interfaceSpec("New todo"),
    details: interfaceSpec("Todo details"),
    settingsLayout: {
      root: "card",
      elements: {
        card: { type: "Card", props: { title: "Settings" }, children: ["outlet"] },
        outlet: { type: "Outlet", props: {}, children: [] },
      },
    },
    settingsIndex: interfaceSpec("Settings index"),
    profile: interfaceSpec("Profile"),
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
  test("keeps the layout mounted while popstate replaces the Outlet interface", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    window.history.replaceState(null, "", "/");
    const router = createBrowserRouterAdapter(window);
    render(<ResourceRenderer resource={resource} router={router} />);
    const draft = screen.getByLabelText("Persistent draft") as HTMLInputElement;
    fireEvent.change(draft, { target: { value: "keep me" } });
    expect(screen.getByRole("heading", { name: "Home" })).toBeTruthy();

    window.history.pushState(null, "", "/todos/task%201");
    fireEvent.popState(window);

    expect(screen.getByRole("heading", { name: "Todo details" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Home" })).toBeNull();
    expect(screen.getByLabelText("Persistent draft")).toBe(draft);
    expect(draft.value).toBe("keep me");

    window.history.pushState(null, "", "/");
    fireEvent.popState(window);
    expect(screen.getByRole("heading", { name: "Home" })).toBeTruthy();
    expect(screen.getByLabelText("Persistent draft")).toBe(draft);
    expect(fetch).not.toHaveBeenCalled();
  });

  test("renders a controlled not-found state for an unknown direct path", () => {
    window.history.replaceState(null, "", "/missing");

    render(<ResourceRenderer
      resource={resource}
      router={createBrowserRouterAdapter(window)}
    />);

    expect(screen.getByRole("alert").textContent).toContain("/missing");
  });

  test("renders nested layout Outlets for a direct deep link", () => {
    window.history.replaceState(null, "", "/settings/profile");

    render(<ResourceRenderer
      resource={resource}
      router={createBrowserRouterAdapter(window)}
    />);

    expect(screen.getByRole("heading", { name: "Settings" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Profile" })).toBeTruthy();
  });

  test("keeps rendering a legacy resource without a route tree", () => {
    render(<ResourceRenderer resource={{
      ...resource,
      routes: undefined,
      interfaces: undefined,
      interface: interfaceSpec("Legacy"),
    }} />);

    expect(screen.getByRole("heading", { name: "Legacy" })).toBeTruthy();
  });

  test("dispatches NavigationItem.action through the router and preserves history", () => {
    window.history.replaceState(null, "", "/");
    const routedResource = structuredClone(resource);
    const layout = routedResource.interfaces!.layout!;
    layout.elements.main.children = ["navigation", "outlet"];
    layout.elements.navigation = {
      type: "NavigationItem",
      props: {
        label: "Open details",
        action: {
          type: "navigate",
          to: { route: "details", params: { todoId: "task 1" } },
        },
      },
      children: [],
    };

    render(<ResourceRenderer
      resource={routedResource}
      router={createBrowserRouterAdapter(window)}
    />);
    fireEvent.click(screen.getByRole("button", { name: "Open details" }));

    expect(window.location.pathname).toBe("/todos/task%201");
    expect(screen.getByRole("heading", { name: "Todo details" })).toBeTruthy();

    window.history.replaceState(null, "", "/");
    fireEvent.popState(window);
    expect(screen.getByRole("heading", { name: "Home" })).toBeTruthy();
  });

  test("reports NavigationItem action errors and keeps items without actions passive", async () => {
    window.history.replaceState(null, "", "/");
    const routedResource = structuredClone(resource);
    const layout = routedResource.interfaces!.layout!;
    layout.elements.main.children = ["broken", "passive", "outlet"];
    layout.elements.broken = {
      type: "NavigationItem",
      props: {
        label: "Broken",
        action: { type: "navigate", to: { route: "unknown" } },
      },
      children: [],
    };
    layout.elements.passive = {
      type: "NavigationItem",
      props: { label: "Passive" },
      children: [],
    };

    render(<ResourceRenderer resource={routedResource} />);
    fireEvent.click(screen.getByRole("button", { name: "Broken" }));

    expect((await screen.findByRole("alert")).textContent).toContain("Unknown route");
    expect(screen.queryByRole("button", { name: "Passive" })).toBeNull();
    expect(screen.getByText("Passive")).toBeTruthy();
    expect(window.location.pathname).toBe("/");
  });
});
