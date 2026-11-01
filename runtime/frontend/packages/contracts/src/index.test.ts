import { describe, expect, test } from "vitest";
import {
  graphqlDataSourceSchema,
  resourceManifestSchema,
  routeTreeSchema,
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
      routeExports: [{ id: "details", route: "details" }],
      dependencies: [{ alias: "users", resource: "users" }],
      visualizations: [{ id: "trend", file: "visualizations/trend.json" }],
    });
    expect(value.id).toBe("dashboard");
    expect(value.routing?.file).toBe("routes.json");
    expect(value.routeExports?.[0]?.route).toBe("details");
    expect(value.dependencies?.[0]?.resource).toBe("users");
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

  test("accepts an isolated dependency mount and rejects mixed mount content", () => {
    const value = routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        interface: "layout",
        children: [
          {
            id: "usersMount",
            path: "users",
            mount: { dependency: "users" },
          },
        ],
      },
    });
    expect(value.root.children?.[0]?.mount?.dependency).toBe("users");

    expect(() => routeTreeSchema.parse({
      version: 1,
      root: {
        id: "root",
        children: [{
          id: "usersMount",
          mount: { dependency: "users" },
          interface: "local",
        }],
      },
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
