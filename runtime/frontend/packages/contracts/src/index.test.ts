import { describe, expect, test } from "vitest";
import { resourceManifestSchema } from "./index.ts";

describe("declaration contracts", () => {
  test("accepts a complete resource manifest", () => {
    const value = resourceManifestSchema.parse({
      manifestVersion: 1, version: "0.1.0",
      id: "dashboard",
      ui: { script: "ui/app.js" },
      queries: [{ id: "stories", file: "graphql/stories.graphql" }],
    });
    expect(value.id).toBe("dashboard");
    expect(resourceManifestSchema.safeParse({...value, routing: {file:"routes.json"}}).success).toBe(false);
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

});

test("source-sqlite projects through a connection catalog", () => {
  const accepts = (catalog: string, extra = {}) => resourceManifestSchema.safeParse({
    manifestVersion: 1, version: "0.1.0", id: "news", queries: [], ui: { script: "ui/app.js" },
    storage: {driver: "sqlite", path: "news.sqlite"}, eventSource: "jobs",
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

test("managed projects omit DuckDB storage and reserve write checks for SQLite", () => {
  const pkg = {manifestVersion: 1, version: "1.0.0", id: "stock"};
  const event = {type: "edit", table: "edits", schema: "edit.json"};
  expect(resourceManifestSchema.safeParse({...pkg, dataTypes: [event]}).success).toBe(true);
  for (const extra of [
    {storage: {driver: "duckdb", path: "stock.duckdb"}},
    {dataTypes: [{...event, writeCheck: "checks"}]}, {eventSource: "jobs"},
  ]) expect(resourceManifestSchema.safeParse({...pkg, ...extra}).success).toBe(false);
});

test("live REST mounts have no Airbyte sync destination or pre-authorized origin", () => {
  const manifest = {
    manifestVersion: 1, version: "0.1.0", id: "feed", ui: {script:"ui/bundle.js"}, queries: [],
    restConnectors: {news:{file:"rest/news.json"}},
    restConnections: {feed:{restConnector:"news", prefill:{domain:"example.org"}}},
    restMounts: [{restConnection:"feed", schema:"stories"}],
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
