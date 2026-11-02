import { describe, expect, test } from "vitest";
import { resolveProjectLocation } from "./resource-selection.js";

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
});
