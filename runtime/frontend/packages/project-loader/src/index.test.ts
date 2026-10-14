import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, test } from "vitest";
import { compileResource } from "./index.ts";


const temporaryDirectories: string[] = [];

async function createResource() {
  const root = await mkdtemp(path.join(os.tmpdir(), "datapath-loader-"));
  temporaryDirectories.push(root);
  await mkdir(path.join(root, "ui"));
  await mkdir(path.join(root, "graphql"));
  await mkdir(path.join(root, "visualizations"));
  await writeFile(path.join(root, "index.json"), JSON.stringify({
    version: 1,
    id: "dashboard",
    entrypoint: { interface: "main" },
    interfaces: [{ id: "main", file: "ui/main.json" }],
    queries: [{ id: "stories", file: "graphql/stories.graphql" }],
    visualizations: [{ id: "trend", file: "visualizations/trend.json" }],
  }));
  await writeFile(path.join(root, "ui/main.json"), JSON.stringify({ root: "main", elements: {} }));
  await writeFile(path.join(root, "graphql/stories.graphql"), "query Stories { stories { id } }");
  await writeFile(path.join(root, "visualizations/trend.json"), JSON.stringify({
    version: 1,
    id: "trend",
    renderer: "vega-lite",
    data: {
      source: "graphql",
      queryId: "stories",
      endpoint: "/graphql",
      resultPath: ["data", "stories"],
    },
    spec: { $file: "trend.vl.json" },
  }));
  await writeFile(path.join(root, "visualizations/trend.vl.json"), JSON.stringify({
    mark: "bar",
    encoding: {},
  }));
  return root;
}

afterEach(async () => {
  await Promise.all(temporaryDirectories.splice(0).map((directory) => rm(directory, {
    recursive: true,
    force: true,
  })));
});

describe("compileResource", () => {
  test("compiles UI, queries, visualization declarations, and native specs", async () => {
    const root = await createResource();
    const resource = await compileResource(root);
    expect(resource.id).toBe("dashboard");
    expect(resource.queries.stories?.document).toContain("query Stories");
    expect(resource.visualizations.trend?.spec).toEqual({ mark: "bar", encoding: {} });
  });

  test("rejects references that escape the resource", async () => {
    const root = await createResource();
    const manifest = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(path.join(root, "index.json"), "utf8"),
    ));
    manifest.interfaces[0].file = "../outside.json";
    await writeFile(path.join(root, "index.json"), JSON.stringify(manifest));
    await expect(compileResource(root)).rejects.toThrow("escapes its directory");
  });

  test("rejects visualization id mismatches", async () => {
    const root = await createResource();
    const declaration = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(path.join(root, "visualizations/trend.json"), "utf8"),
    ));
    declaration.id = "other";
    await writeFile(path.join(root, "visualizations/trend.json"), JSON.stringify(declaration));
    await expect(compileResource(root)).rejects.toThrow("Visualization id mismatch");
  });

  test("rejects visualizations that reference unknown queries", async () => {
    const root = await createResource();
    const declaration = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(path.join(root, "visualizations/trend.json"), "utf8"),
    ));
    declaration.data.queryId = "missing";
    await writeFile(path.join(root, "visualizations/trend.json"), JSON.stringify(declaration));
    await expect(compileResource(root)).rejects.toThrow("uses unknown query");
  });

  test("reports invalid JSON with its file path", async () => {
    const root = await createResource();
    await writeFile(path.join(root, "ui/main.json"), "{");
    await expect(compileResource(root)).rejects.toThrow("Cannot read JSON file");
  });
});
