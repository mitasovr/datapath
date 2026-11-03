// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React, { useSyncExternalStore } from "react";
import type { CompiledResource, RouteTree } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";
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

  test("exposes merged typed search values to parent and leaf interfaces", () => {
    const routedResource = structuredClone(resource);
    routedResource.routes!.root.search = {
      interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
    };
    const settings = routedResource.routes!.root.children!.find(
      (route) => route.id === "settings",
    )!;
    settings.search = {
      tag: { type: "array", items: { type: "string", allowEmpty: false }, default: [] },
    };
    const layout = routedResource.interfaces!.layout!;
    layout.elements.main.children = ["interval", "outlet"];
    layout.elements.interval = {
      type: "Text",
      props: { value: { $context: ["search", "interval"] } },
      children: [],
    };
    const profile = routedResource.interfaces!.profile!;
    profile.elements.card.children = ["tags"];
    profile.elements.tags = {
      type: "ForEach",
      props: { items: { $context: ["search", "tag"] }, as: "tag" },
      children: ["tag"],
    };
    profile.elements.tag = {
      type: "Text",
      props: { value: { $context: ["tag"] } },
      children: [],
    };
    window.history.replaceState(
      null,
      "",
      "/settings/profile?interval=1h&tag=backend&tag=urgent",
    );

    render(<ResourceRenderer resource={routedResource} />);

    expect(screen.getByText("1h")).toBeTruthy();
    expect(screen.getByText("backend")).toBeTruthy();
    expect(screen.getByText("urgent")).toBeTruthy();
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

  test("dispatches updateSearch and rerenders every search context consumer", () => {
    window.history.replaceState(null, "", "/?interval=1h&foreign=keep#summary");
    const routedResource = structuredClone(resource);
    routedResource.routes!.root.search = {
      interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
    };
    const layout = routedResource.interfaces!.layout!;
    layout.elements.main.children = ["change", "interval", "outlet"];
    layout.elements.change = {
      type: "NavigationItem",
      props: {
        label: "Use 24 hours",
        action: { type: "updateSearch", set: { interval: "24h" } },
      },
      children: [],
    };
    layout.elements.interval = {
      type: "Text",
      props: { value: { $context: ["search", "interval"] } },
      children: [],
    };

    render(<ResourceRenderer resource={routedResource} />);
    expect(screen.getByText("1h")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Use 24 hours" }));

    expect(screen.getByText("24h")).toBeTruthy();
    expect(window.location.search).toBe("?foreign=keep&interval=24h");
    expect(window.location.hash).toBe("#summary");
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
