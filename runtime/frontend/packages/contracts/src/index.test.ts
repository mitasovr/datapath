import { describe, expect, test } from "vitest";
import {
  graphqlDataSourceSchema,
  resourceManifestSchema,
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
      visualizations: [{ id: "trend", file: "visualizations/trend.json" }],
    });
    expect(value.id).toBe("dashboard");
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
