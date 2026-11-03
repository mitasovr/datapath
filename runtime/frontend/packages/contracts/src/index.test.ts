import { describe, expect, test } from "vitest";
import {
  graphqlDataSourceSchema,
  resourceManifestSchema,
  routeTreeSchema,
  validateRouteTree,
  visualizationSchema,
} from "./index.ts";


describe("declaration contracts", () => {
  test("accepts a complete resource manifest", () => {
    const value = resourceManifestSchema.parse({
      version: 1,
      id: "dashboard",
      entrypoint: { interface: "main" },
      interfaces: [{ id: "main", file: "ui/main.json" }],
      queries: [{ id: "stories", file: "graphql/stories.graphql" }],
      routing: { file: "routes.json" },
      visualizations: [{ id: "trend", file: "visualizations/trend.json" }],
    });
    expect(value.id).toBe("dashboard");
    expect(value.routing?.file).toBe("routes.json");
  });

  test("rejects legacy cross-resource declarations", () => {
    expect(() => resourceManifestSchema.parse({
      version: 1,
      id: "dashboard",
      entrypoint: { interface: "main" },
      interfaces: [{ id: "main", file: "ui/main.json" }],
      queries: [],
      visualizations: [],
      dependencies: [{ alias: "todos", resource: "todos" }],
      routeExports: [{ id: "home", route: "home" }],
    })).toThrow();
  });

  test("rejects legacy route mounts", () => {
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        children: [{ id: "todos", mount: { dependency: "todos" } }],
      },
    })).toThrow();
  });

  test("accepts a nested relative route tree", () => {
    const value = routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [
          { id: "list", index: true, interface: "list" },
          {
            id: "details",
            path: ":todoId",
            interface: "details",
            children: [
              { id: "edit", path: "edit", interface: "edit" },
            ],
          },
        ],
      },
    });

    expect(value.root.children?.[1]?.path).toBe(":todoId");
  });

  test("accepts typed search parameter declarations", () => {
    const value = routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        search: {
          interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
          archived: { type: "boolean", default: false },
          limit: { type: "integer", minimum: 1, maximum: 100, default: 20 },
          score: { type: "number", minimum: 0 },
          query: { type: "string", allowEmpty: false },
          tag: {
            type: "array",
            items: { type: "string", allowEmpty: false },
            default: [],
          },
        },
      },
    });

    expect(value.root.search?.interval.default).toBe("24h");
  });

  test("rejects invalid search defaults and duplicate active-chain names", () => {
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        search: { interval: { type: "enum", values: ["1h"], default: "24h" } },
      },
    })).toThrow();
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        search: {
          page: {
            type: "array",
            items: { type: "integer", default: 1 },
            default: ["not-an-integer"],
          },
        },
      },
    })).toThrow();

    const tree = routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        search: { interval: { type: "string" } },
        children: [{
          id: "dashboard",
          index: true,
          search: { interval: { type: "string" } },
        }],
      },
    });
    expect(validateRouteTree(tree, new Set())).toContain(
      'route "dashboard" redeclares search parameter "interval" from an ancestor',
    );
  });

  test("rejects structurally invalid route nodes", () => {
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "list", index: true, path: "list", interface: "list" },
        ],
      },
    })).toThrow();
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: { id: "root", path: "/absolute", interface: "main" },
    })).toThrow();
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: { id: "root", path: "../admin", interface: "main" },
    })).toThrow();
  });

  test("rejects empty identifiers and unsupported renderers", () => {
    expect(() => graphqlDataSourceSchema.parse({
      source: "graphql",
      queryId: "",
      endpoint: "/graphql",
      resultPath: ["data"],
    })).toThrow();
    expect(() => visualizationSchema.parse({
      version: 1,
      id: "trend",
      renderer: "custom",
      spec: { $file: "trend.json" },
      data: {
        source: "graphql",
        queryId: "stories",
        endpoint: "/graphql",
        resultPath: ["data", "stories"],
      },
    })).toThrow();
  });

  test("accepts page-parameter bindings and rejects a variable with two sources", () => {
    expect(graphqlDataSourceSchema.parse({
      source: "graphql",
      queryId: "stories",
      endpoint: "/graphql",
      parameterBindings: { interval: "interval", tags: "tags" },
      resultPath: ["data", "stories"],
    }).parameterBindings).toEqual({ interval: "interval", tags: "tags" });

    expect(() => graphqlDataSourceSchema.parse({
      source: "graphql",
      queryId: "stories",
      endpoint: "/graphql",
      variables: { interval: "24h" },
      parameterBindings: { interval: "interval" },
      resultPath: ["data", "stories"],
    })).toThrow(/interval.*variables.*parameterBindings/i);
  });

  test("accepts the declarative task tracker renderer", () => {
    const value = visualizationSchema.parse({
      version: 1,
      id: "project_gantt",
      renderer: "task-tracker",
      spec: { $file: "project-gantt.task-tracker.json" },
      data: {
        source: "graphql",
        queryId: "task_timeline",
        endpoint: "/graphql",
        resultPath: ["data", "main__tasks__task_timeline"],
      },
    });
    expect(value.renderer).toBe("task-tracker");
  });
});
