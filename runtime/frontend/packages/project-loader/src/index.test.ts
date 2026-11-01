import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, test } from "vitest";
import { compileProject, compileResource } from "./index.ts";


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

async function addRouting(root: string, routes: unknown) {
  const manifestFile = path.join(root, "index.json");
  const manifest = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
    readFile(manifestFile, "utf8"),
  ));
  manifest.interfaces.push(
    { id: "layout", file: "ui/layout.json" },
    { id: "details", file: "ui/details.json" },
  );
  manifest.routing = { file: "routes.json" };
  await writeFile(manifestFile, JSON.stringify(manifest));
  await writeFile(path.join(root, "ui/layout.json"), JSON.stringify({ root: "layout", elements: {} }));
  await writeFile(path.join(root, "ui/details.json"), JSON.stringify({ root: "details", elements: {} }));
  await writeFile(path.join(root, "routes.json"), JSON.stringify(routes));
}

afterEach(async () => {
  await Promise.all(temporaryDirectories.splice(0).map((directory) => rm(directory, {
    recursive: true,
    force: true,
  })));
});

describe("compileResource", () => {
  test("compiles every resource in the routed UI example as one catalog", async () => {
    const projectRoot = path.resolve(
      path.dirname(new URL(import.meta.url).pathname),
      "../../../../../examples/ui-vega/.datapath",
    );

    const project = await compileProject(projectRoot);

    expect(project.defaultResource).toBe("dashboard");
    expect(Object.keys(project.resources)).toEqual(["dashboard", "todos", "banking"]);
    expect(project.resources.dashboard?.dependencies).toEqual({ todos: "todos" });
    expect(project.resources.todos?.routeExports?.todoDetails).toBe("todoDetails");
    expect(
      project.resources.dashboard?.interfaces?.dashboard?.elements["todo-details-item"]?.props.action,
    ).toEqual({
      type: "navigate",
      to: {
        dependency: "todos",
        route: "todoDetails",
        params: { todoId: "example" },
      },
    });
  });

  test("compiles the routed todo example and its exported page contract", async () => {
    const todosRoot = path.resolve(
      path.dirname(new URL(import.meta.url).pathname),
      "../../../../../examples/ui-vega/.datapath/resources/todos",
    );

    const resource = await compileResource(todosRoot);

    expect(resource.routeExports).toEqual({
      home: "home",
      newTodo: "newTodo",
      todoDetails: "todoDetails",
      editTodo: "editTodo",
    });
    expect(resource.routes).toEqual({
      version: 1,
      root: {
        id: "home",
        path: "todos",
        interface: "layout",
        children: [
          { id: "todoList", index: true, interface: "list" },
          { id: "newTodo", path: "new", interface: "create" },
          {
            id: "todoDetails",
            path: ":todoId",
            interface: "details",
            children: [{ id: "editTodo", path: "edit", interface: "edit" }],
          },
        ],
      },
    });
    expect(resource.interfaces.list?.elements["todo-table"]?.props.rowAction).toEqual({
      type: "navigate",
      to: {
        route: "todoDetails",
        params: { todoId: { $context: ["row", "uuid"] } },
      },
    });
    expect(resource.queries.todo_by_id?.document).toContain(
      "todos__list__todo_by_id(uuid: $todoId)",
    );
  });

  test("compiles UI, queries, visualization declarations, and native specs", async () => {
    const root = await createResource();
    const resource = await compileResource(root);
    expect(resource.id).toBe("dashboard");
    expect(resource.queries.stories?.document).toContain("query Stories");
    expect(resource.visualizations.trend?.spec).toEqual({ mark: "bar", encoding: {} });
  });

  test("compiles all interfaces and a deterministic route tree", async () => {
    const root = await createResource();
    await addRouting(root, {
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [
          { id: "index", index: true, interface: "main" },
          { id: "details", path: ":todoId", interface: "details" },
        ],
      },
    });

    const resource = await compileResource(root);

    expect(Object.keys(resource.interfaces)).toEqual(["main", "layout", "details"]);
    expect(resource.routes).toEqual({
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [
          { id: "index", index: true, interface: "main" },
          { id: "details", path: ":todoId", interface: "details" },
        ],
      },
    });
  });

  test("compiles route exports, dependencies, and mount declarations", async () => {
    const root = await createResource();
    await addRouting(root, {
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [{
          id: "usersMount",
          path: "users",
          mount: { dependency: "users" },
        }],
      },
    });
    const manifestFile = path.join(root, "index.json");
    const manifest = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(manifestFile, "utf8"),
    ));
    manifest.dependencies = [{ alias: "users", resource: "users" }];
    manifest.routeExports = [{ id: "home", route: "root" }];
    await writeFile(manifestFile, JSON.stringify(manifest));

    const resource = await compileResource(root);

    expect(resource.dependencies).toEqual({ users: "users" });
    expect(resource.routeExports).toEqual({ home: "root" });
    expect(resource.routes?.root.children?.[0]?.mount?.dependency).toBe("users");
  });

  test("rejects an export that references an unknown local route", async () => {
    const root = await createResource();
    await addRouting(root, {
      version: 1,
      root: { id: "root", interface: "layout" },
    });
    const manifestFile = path.join(root, "index.json");
    const manifest = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(manifestFile, "utf8"),
    ));
    manifest.routeExports = [{ id: "missing", route: "missing" }];
    await writeFile(manifestFile, JSON.stringify(manifest));

    await expect(compileResource(root)).rejects.toThrow("unknown route");
  });

  test.each([
    ["unknown interface", { version: 1, root: { id: "root", interface: "missing" } }, "unknown interface"],
    ["duplicate id", {
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "page", path: "one", interface: "main" },
          { id: "page", path: "two", interface: "details" },
        ],
      },
    }, "duplicate route id"],
    ["colliding sibling path", {
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "first", path: ":todoId", interface: "main" },
          { id: "second", path: ":otherId", interface: "details" },
        ],
      },
    }, "colliding sibling path"],
    ["multiple index routes", {
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "first", index: true, interface: "main" },
          { id: "second", index: true, interface: "details" },
        ],
      },
    }, "multiple index routes"],
  ])("rejects %s", async (_label, routes, message) => {
    const root = await createResource();
    await addRouting(root, routes);
    await expect(compileResource(root)).rejects.toThrow(message);
  });

  test("rejects a routing file that escapes the resource", async () => {
    const root = await createResource();
    const manifestFile = path.join(root, "index.json");
    const manifest = JSON.parse(await import("node:fs/promises").then(({ readFile }) =>
      readFile(manifestFile, "utf8"),
    ));
    manifest.routing = { file: "../routes.json" };
    await writeFile(manifestFile, JSON.stringify(manifest));

    await expect(compileResource(root)).rejects.toThrow("escapes its directory");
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
