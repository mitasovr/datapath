// @vitest-environment happy-dom

import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";
import type { TaskTimelineRecord } from "./task-tracker.js";

const records: TaskTimelineRecord[] = [
  event("root", "DP-ROOT1", "title", "Root", 1),
  event("root", "DP-ROOT1", "status", "in_progress", 2),
  event("leaf-a", "DP-LEAF1", "title", "Verified leaf", 3),
  event("leaf-a", "DP-LEAF1", "related_uuid", "root", 4),
  event("leaf-a", "DP-LEAF1", "status", "verified", 5),
  event("branch", "DP-BRAN1", "title", "Active branch", 6),
  event("branch", "DP-BRAN1", "related_uuid", "root", 7),
  event("branch", "DP-BRAN1", "status", "in_progress", 8),
  event("leaf-b", "DP-LEAF2", "title", "Blocked leaf", 9),
  event("leaf-b", "DP-LEAF2", "related_uuid", "branch", 10),
  event("leaf-b", "DP-LEAF2", "status", "blocked", 11),
  event("leaf-b", "DP-LEAF2", "description", "Blocked details", 12),
];

function event(uuid: string, taskId: string, field: string, value: string, order: number): TaskTimelineRecord {
  return {
    event_uuid: `event-${order}`,
    uuid,
    task_id: taskId,
    created_at: `2026-11-03T10:${String(order).padStart(2, "0")}:00Z`,
    event_order: String(order).padStart(20, "0"),
    field,
    value,
  };
}

function resource(): CompiledResource {
  return {
    id: "tasks",
    queries: { timeline: { id: "timeline", document: "query Timeline { tasks { uuid } }" } },
    visualizations: {
      tracker: {
        version: 1,
        id: "tracker",
        renderer: "task-tracker",
        title: "Tasks",
        data: { source: "graphql", queryId: "timeline", endpoint: "/graphql", resultPath: ["data", "tasks"] },
        spec: {},
      },
    },
    interface: { root: "tracker", elements: {} },
    interfaces: {
      tasks: {
        root: "tracker",
        elements: {
          tracker: { type: "Visualization", props: { visualizationId: "tracker" }, children: [] },
        },
      },
    },
    routes: {
      version: 1,
      root: {
        id: "tasks",
        path: "tasks",
        interface: "tasks",
        search: {
          interval: { type: "enum", values: ["all", "24h", "7d", "30d"], default: "all" },
          status: {
            type: "array",
            items: { type: "enum", values: ["not_started", "in_progress", "blocked", "verified", "rejected"] },
            default: ["not_started", "in_progress", "blocked", "verified", "rejected"],
          },
          task: { type: "array", items: { type: "string", allowEmpty: false }, default: [] },
          detail: { type: "string", allowEmpty: false },
        },
      },
    },
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

test("hydrates interval, status, selection, and details from a direct URL", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { tasks: records } }),
  } as Response)));
  window.history.replaceState(
    null,
    "",
    "/tasks?interval=7d&status=in_progress&status=blocked&task=DP-BRAN1&detail=DP-LEAF2&foreign=keep",
  );

  render(<ResourceRenderer resource={resource()} />);

  expect(await screen.findByTestId("task-tracker")).toBeTruthy();
  expect((screen.getByLabelText("Timeline interval") as HTMLSelectElement).value).toBe("7d");
  expect(screen.getByRole("button", { name: "In progress" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: "Verified" }).getAttribute("aria-pressed")).toBe("false");
  expect(screen.getByRole("button", { name: "DP-BRAN1 Active branch" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("dialog", { name: "DP-LEAF2 Blocked leaf" }).textContent).toContain("Blocked details");
  expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
    "DP-ROOT1", "DP-BRAN1", "DP-LEAF2",
  ]);
});

test("writes tracker actions to the URL and reacts to external navigation", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { tasks: records } }),
  } as Response)));
  window.history.replaceState(null, "", "/tasks?foreign=keep&foreign=twice");
  render(<ResourceRenderer resource={resource()} />);
  expect(await screen.findByTestId("task-tracker")).toBeTruthy();

  fireEvent.change(screen.getByLabelText("Timeline interval"), { target: { value: "30d" } });
  fireEvent.click(screen.getByRole("button", { name: "Verified" }));
  fireEvent.click(screen.getByRole("button", { name: "DP-BRAN1 Active branch" }));
  fireEvent.click(screen.getByRole("button", { name: "Open details for DP-LEAF2 Blocked leaf" }));

  await waitFor(() => {
    const parameters = new URLSearchParams(window.location.search);
    expect(parameters.get("interval")).toBe("30d");
    expect(parameters.getAll("status")).not.toContain("verified");
    expect(parameters.getAll("task")).toEqual(["DP-BRAN1"]);
    expect(parameters.get("detail")).toBe("DP-LEAF2");
    expect(parameters.getAll("foreign")).toEqual(["keep", "twice"]);
  });

  window.history.pushState(null, "", "/tasks?interval=24h&status=verified&task=DP-LEAF1&foreign=keep");
  fireEvent.popState(window);

  await waitFor(() => expect((screen.getByLabelText("Timeline interval") as HTMLSelectElement).value).toBe("24h"));
  expect(screen.getByRole("button", { name: "Verified" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: "In progress" }).getAttribute("aria-pressed")).toBe("false");
  expect(screen.getByRole("button", { name: "DP-LEAF1 Verified leaf" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
    "DP-ROOT1", "DP-LEAF1",
  ]);
});

test("accepts legacy UUID task links and writes canonical short task IDs", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { tasks: records } }),
  } as Response)));
  window.history.replaceState(null, "", "/tasks?task=branch&foreign=keep");
  render(<ResourceRenderer resource={resource()} />);

  expect(await screen.findByTestId("task-tracker")).toBeTruthy();
  expect(screen.getByRole("button", { name: "DP-BRAN1 Active branch" }).getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(screen.getByRole("button", { name: "DP-LEAF2 Blocked leaf" }));

  await waitFor(() => {
    const parameters = new URLSearchParams(window.location.search);
    expect(parameters.getAll("task")).toEqual(["DP-BRAN1", "DP-LEAF2"]);
    expect(parameters.get("foreign")).toBe("keep");
  });
});

test("falls back for invalid filters and does not hide the tracker for unknown task IDs", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { tasks: records } }),
  } as Response)));
  window.history.replaceState(
    null,
    "",
    "/tasks?interval=unsupported&status=unknown&task=missing&detail=missing&foreign=keep",
  );
  render(<ResourceRenderer resource={resource()} />);

  expect(await screen.findByTestId("task-tracker")).toBeTruthy();
  expect((screen.getByLabelText("Timeline interval") as HTMLSelectElement).value).toBe("all");
  expect(screen.getAllByTestId("tree-row")).toHaveLength(4);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(new URLSearchParams(window.location.search).get("task")).toBe("missing");
  expect(new URLSearchParams(window.location.search).get("foreign")).toBe("keep");
});
