import { describe, expect, test } from "vitest";
import {
  graphqlDataSourceSchema,
  resourceManifestSchema,
  routeTreeSchema,
  validateRouteTree,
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
    });
    expect(value.id).toBe("dashboard");
    expect(value.routing?.file).toBe("routes.json");
  });

  test("accepts inline SQLite data types and rejects legacy declarations", () => {
    const manifest = {
      version: 1,
      id: "events",
      entrypoint: { interface: "main" },
      interfaces: [{ id: "main", file: "ui/main.json" }],
      queries: [],
      storage: { driver: "sqlite", path: "events.sqlite" },
      dataTypes: [{
        type: "event",
        schema: "schemas/event.json",
        table: "events",
        writeCheck: "violations",
      }],
    };
    expect(resourceManifestSchema.parse(manifest).dataTypes).toEqual(manifest.dataTypes);
    expect(resourceManifestSchema.safeParse({ ...manifest, dataTypes: ["event.json"] }).success).toBe(false);
    expect(resourceManifestSchema.safeParse({
      ...manifest,
      storage: { ...manifest.storage, views: [] },
    }).success).toBe(false);
  });

  test("rejects legacy cross-resource declarations", () => {
    expect(() => resourceManifestSchema.parse({
      version: 1,
      id: "dashboard",
      entrypoint: { interface: "main" },
      interfaces: [{ id: "main", file: "ui/main.json" }],
      queries: [],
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

  test("rejects empty GraphQL query identifiers", () => {
    expect(() => graphqlDataSourceSchema.parse({
      source: "graphql",
      queryId: "",
      endpoint: "/graphql",
      resultPath: ["data"],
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


});
