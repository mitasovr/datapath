import { describe, expect, test } from "vitest";
import {
  resourceManifestSchema,
  routeTreeSchema,
  validateRouteTree,
} from "./index.ts";


describe("declaration contracts", () => {
  test("accepts a complete resource manifest", () => {
    const value = resourceManifestSchema.parse({
      manifestVersion: 1, version: "0.1.0",
      id: "dashboard",
      ui: { script: "ui/app.js" },
      queries: [{ id: "stories", file: "graphql/stories.graphql" }],
      routing: { file: "routes.json" },
    });
    expect(value.id).toBe("dashboard");
    expect(value.routing?.file).toBe("routes.json");
  });

  test("accepts inline SQLite data types and rejects legacy declarations", () => {
    const manifest = {
      manifestVersion: 1, version: "0.1.0",
      id: "events",
      ui: { script: "ui/app.js" },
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

  test("validates exact package pins independently of the manifest format", () => {
    const resource = {
      id: "wrapper", manifestVersion: 1, version: "0.1.0-alpha.1+local",
      dependencies: { catalog: "1.2.3" },
    };
    expect(resourceManifestSchema.parse(resource)).toEqual(resource);
    for (const change of [
      { manifestVersion: "1.0.0" }, { version: "1.0.0-01" }, { version: "01.2.3" },
      { dependencies: { catalog: "1.x" } }, { dependencies: { "bad-id": "1.0.0" } },
      { manifestVersion: undefined }, { version: 1 }, { resourceVersion: "0.1.0" },
      { version: undefined, ui: {script: "ui/app.js"}, queries: [] },
    ]) expect(resourceManifestSchema.safeParse({...resource, ...change}).success).toBe(false);
    const ui = { id: "old", ui: {script: "ui/app.js"}, queries: [] };
    expect(resourceManifestSchema.safeParse({...ui, version: 1}).success).toBe(false);
    expect(resourceManifestSchema.safeParse({...ui, manifestVersion: 1}).success).toBe(false);
  });

  test("rejects legacy cross-resource declarations", () => {
    expect(() => resourceManifestSchema.parse({
      manifestVersion: 1, version: "0.1.0",
      id: "dashboard",
      ui: { script: "ui/app.js" },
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
        children: [
          { id: "list", index: true },
          {
            id: "details",
            path: ":todoId",
            children: [
              { id: "edit", path: "edit" },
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
    expect(validateRouteTree(tree)).toContain(
      'route "dashboard" redeclares search parameter "interval" from an ancestor',
    );
  });

  test("rejects structurally invalid route nodes", () => {
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "list", index: true, path: "list" },
        ],
      },
    })).toThrow();
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: { id: "root", path: "/absolute" },
    })).toThrow();
    expect(() => routeTreeSchema.parse({
      version: 1,
      root: { id: "root", path: "../admin" },
    })).toThrow();
  });
});

test("source-sqlite projects through a connection catalog", () => {
  const accepts = (catalog: string, extra = {}) => resourceManifestSchema.safeParse({
    manifestVersion: 1, version: "0.1.0", id: "news", queries: [], ui: { script: "ui/app.js" },
    connectors: { local: { type: "source-sqlite", ...extra } },
    connections: { feed: { connector: "local", destination: "runs", config: {path: "~/test.db"}, configuredCatalog: catalog } },
  }).success;
  expect(accepts("catalogs/items.json")).toBe(true);
  // Only the host registry decides which well-formed source IDs are installed.
  expect(accepts("catalogs/items.json", { type: "source-example" })).toBe(true);
  expect(accepts("catalogs/items.json", { type: "source-../example" })).toBe(false);
  expect(accepts("catalogs/../items.json")).toBe(false);
  expect(accepts("catalogs/items.json", { path: "/tmp/x" })).toBe(false);
});

test("live REST mounts have no Airbyte sync destination or pre-authorized origin", () => {
  const manifest = {
    manifestVersion: 1, version: "0.1.0", id: "feed", ui: {script:"ui/bundle.js"}, queries: [],
    restConnectors: {news:{file:"rest/news.json"}},
    restConnections: {feed:{restConnector:"news", prefill:{domain:"example.org"}}},
    storage: {driver:"duckdb", path:"news.duckdb", restMounts:[{restConnection:"feed", schema:"stories"}]},
  };
  expect(resourceManifestSchema.safeParse(manifest).success).toBe(true);
  for (const extra of [
    {connections:{}}, {restConnections:undefined}, {restConnectors:{}},
    {restConnections:{feed:{restConnector:"news",enabled:true}}},
    {storage:{driver:"duckdb",manifest:"rest.yaml"}},
    {storage:{driver:"sqlite",path:"db.sqlite"}},
  ]) expect(resourceManifestSchema.safeParse({...manifest, ...extra}).success).toBe(false);
});

test("slot names are unique within each declared role", () => {
  const parse = (slots: unknown) => resourceManifestSchema.safeParse({
    id: "app", manifestVersion: 1, version: "1.0.0", ui: {script: "app.js", slots},
  });
  for (const slots of [{hosts:["a.b"]}, {provides:["a.b"]}, {hosts:["a"], provides:["a"]}]) {
    expect(parse(slots).data?.ui?.slots).toEqual(slots);
  }
  for (const slots of [null, [], {host:["a"]}, {hosts:"a"}, {hosts:[0]}, {provides:[" "]},
    {hosts:["a","a"]}, {provides:["a","a"]}]) {
    expect(parse(slots).success).toBe(false);
  }
});
