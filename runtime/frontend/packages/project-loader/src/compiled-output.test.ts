import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, expect, test } from "vitest";
import { loadCompiledProject } from "./index.ts";


const temporaryDirectories: string[] = [];

afterEach(async () => {
  await Promise.all(temporaryDirectories.splice(0).map((directory) => rm(directory, {
    recursive: true,
    force: true,
  })));
});

test("loads the authoritative compiled frontend contract without source paths", async () => {
  const frontend = await mkdtemp(path.join(os.tmpdir(), "datapath-compiled-"));
  temporaryDirectories.push(frontend);
  await mkdir(path.join(frontend, "resources"));
  await writeFile(path.join(frontend, "index.json"), JSON.stringify({
    defaultResource: "dashboard",
    resources: [
      { id: "dashboard", label: "Dashboard", file: "resources/dashboard.json", prefix: "home", isDefault: true },
      { id: "todos", label: "Todos", file: "resources/todos.json", prefix: "todos", isDefault: false },
    ],
  }));
  await writeFile(path.join(frontend, "resources/dashboard.json"), JSON.stringify({
    id: "dashboard",
    interface: { root: "main", elements: {} },
    interfaces: { main: { root: "main", elements: {} } },
    queries: {},
    visualizations: {},
  }));
  await writeFile(path.join(frontend, "resources/todos.json"), JSON.stringify({
    id: "todos",
    interface: { root: "main", elements: {} },
    interfaces: { main: { root: "main", elements: {} } },
    queries: {},
    visualizations: {},
  }));

  const project = await loadCompiledProject(frontend);

  expect(project.defaultResource).toBe("dashboard");
  expect(project.resourceCatalog).toEqual([
    { id: "dashboard", label: "Dashboard", prefix: "home", isDefault: true },
    { id: "todos", label: "Todos", prefix: "todos", isDefault: false },
  ]);
  expect(Object.keys(project.resources)).toEqual(["dashboard", "todos"]);
});
