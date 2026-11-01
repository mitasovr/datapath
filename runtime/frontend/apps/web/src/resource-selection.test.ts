import { describe, expect, test } from "vitest";
import type { CompiledResource } from "@datapath/contracts";
import { canonicalPathForSelectedResource } from "./resource-selection.js";

function routedResource(rootPath = "todos"): CompiledResource {
  return {
    id: "todos",
    interface: { root: "page", elements: {} },
    queries: {},
    visualizations: {},
    routes: {
      version: 1,
      root: { id: "home", path: rootPath, interface: "layout", children: [] },
    },
  };
}

describe("canonicalPathForSelectedResource", () => {
  test("maps a legacy root URL to the selected resource root route", () => {
    expect(canonicalPathForSelectedResource("/", "todos", routedResource())).toBe("/todos");
  });

  test("preserves an explicit deep link", () => {
    expect(
      canonicalPathForSelectedResource("/todos/task%201", "todos", routedResource()),
    ).toBeUndefined();
  });

  test("does not redirect without an explicit resource selection", () => {
    expect(canonicalPathForSelectedResource("/", null, routedResource())).toBeUndefined();
  });

  test("does not redirect a resource without a rooted route path", () => {
    expect(canonicalPathForSelectedResource("/", "todos", routedResource(""))).toBeUndefined();
  });
});
