// @vitest-environment happy-dom

import { describe, expect, test, vi } from "vitest";
import {
  createProjectRouterAdapter,
  resolveProjectLocation,
} from "./resource-selection.js";

const index = {
  defaultResource: "dashboard",
  resources: [
    { id: "dashboard", label: "dashboard", file: "resources/dashboard.json", prefix: "home", isDefault: true },
    { id: "todos", label: "todos", file: "resources/todos.json", prefix: "todos", isDefault: false },
  ],
};

describe("resolveProjectLocation", () => {
  test("redirects root to the default resource prefix", () => {
    expect(resolveProjectLocation(new URL("https://example.test/?view=all#top"), index)).toEqual({
      canonicalUrl: "/home?view=all#top",
      entry: index.resources[0],
      internalPath: "/",
    });
  });

  test("selects a resource by prefix and preserves its internal path", () => {
    expect(resolveProjectLocation(
      new URL("https://example.test/todos/task%201?view=full#form"),
      index,
    )).toEqual({
      entry: index.resources[1],
      internalPath: "/task%201",
    });
  });

  test("canonicalizes a legacy resource query without retaining the selector", () => {
    expect(resolveProjectLocation(
      new URL("https://example.test/?resource=todos&view=all#top"),
      index,
    )).toEqual({
      canonicalUrl: "/todos?view=all#top",
      entry: index.resources[1],
      internalPath: "/",
    });
  });

  test("rejects an unknown top-level prefix", () => {
    expect(() => resolveProjectLocation(
      new URL("https://example.test/missing"),
      index,
    )).toThrow("Unknown resource prefix");
  });

  test("publishes the internal path, search, and hash through one stable snapshot", () => {
    window.history.replaceState(null, "", "/todos/task-1?view=compact#summary");
    const router = createProjectRouterAdapter(window, index, index.resources[1]!);

    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=compact",
      hash: "#summary",
    });
    expect(router.getLocation()).toBe(router.getLocation());

    const listener = vi.fn();
    router.subscribe(listener);
    router.navigate("/task-1?view=full#details", "replace");

    expect(listener).toHaveBeenCalledOnce();
    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=full",
      hash: "#details",
    });
  });

  test("publishes an externally produced project location change", () => {
    window.history.replaceState(null, "", "/todos/task-1?view=compact");
    const router = createProjectRouterAdapter(window, index, index.resources[1]!);
    const listener = vi.fn();
    router.subscribe(listener);

    window.history.replaceState(null, "", "/todos/task-1?view=full#details");
    router.notifyLocationChange();

    expect(listener).toHaveBeenCalledOnce();
    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=full",
      hash: "#details",
    });
  });
});
