// @vitest-environment happy-dom

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import React from "react";
import {
  buildTaskTrackerModel,
  formatTimelineDate,
  packTaskCloud,
  placeFloatingTooltip,
  projectTaskRows,
  isTimelineAtRightEdge,
  timelineRightEdge,
  taskActivityOpacity,
  TaskTracker,
  type TaskTimelineRecord,
} from "./task-tracker.js";

const records: TaskTimelineRecord[] = [
  event("root", "title", "Release with a deliberately long title", "2026-10-23T08:00:00Z", 1),
  event("root", "status", "not_started", "2026-10-24T08:00:00Z", 2),
  event("root", "status", "in_progress", "2026-10-25T08:00:00Z", 3),
  event("root", "source", "agent run 42", "2026-10-30T08:00:00Z", 4),
  event("leaf-a", "title", "Selection model", "2026-10-23T09:00:00Z", 5),
  event("leaf-a", "related_uuid", "root", "2026-10-23T09:01:00Z", 6),
  event("leaf-a", "status", "not_started", "2026-10-24T10:00:00Z", 7),
  event("leaf-a", "status", "in_progress", "2026-10-26T10:00:00Z", 8),
  event("leaf-a", "status", "verified", "2026-10-29T10:00:00Z", 9),
  event("branch", "title", "Execution engine", "2026-10-23T10:00:00Z", 10),
  event("branch", "parent_uuid", "root", "2026-10-23T10:01:00Z", 11),
  event("branch", "status", "in_progress", "2026-10-25T12:00:00Z", 12),
  event("leaf-b", "title", "Durable state", "2026-10-23T11:00:00Z", 13),
  event("leaf-b", "related_uuid", "branch", "2026-10-23T11:01:00Z", 14),
  event("leaf-b", "status", "blocked", "2026-10-27T12:00:00Z", 15),
  event("leaf-b", "status", "in_progress", "2026-10-28T12:00:00Z", 16),
];

function event(
  uuid: string,
  field: string,
  value: string | null,
  createdAt: string,
  order: number,
): TaskTimelineRecord {
  return {
    event_uuid: `event-${order}`,
    uuid,
    task_id: ({ root: "DP-ROOT1", "leaf-a": "DP-LEAF1", branch: "DP-BRAN1", "leaf-b": "DP-LEAF2" } as Record<string, string>)[uuid] ?? `DP-${uuid.toUpperCase()}`,
    created_at: createdAt,
    event_order: order.toString().padStart(20, "0"),
    field,
    value,
  };
}

afterEach(cleanup);

describe("task tracker model", () => {
  test("builds aligned rows, leaf status segments, and recursive parent spans", () => {
    const model = buildTaskTrackerModel(records);
    expect(model.rows.map((row) => row.uuid)).toEqual(["root", "leaf-a", "branch", "leaf-b"]);
    expect(model.rows.map((row) => row.rowIndex)).toEqual([0, 1, 2, 3]);
    expect(model.rows.find((row) => row.uuid === "leaf-a")?.timeline.kind).toBe("leaf");
    expect(model.rows.find((row) => row.uuid === "leaf-a")?.timeline.segments).toHaveLength(2);
    expect(model.rows.find((row) => row.uuid === "branch")?.timeline).toMatchObject({
      kind: "parent",
      start: Date.parse("2026-10-27T12:00:00Z"),
      end: Date.parse("2026-10-28T12:00:00Z"),
    });
    expect(model.rows.find((row) => row.uuid === "root")?.timeline).toMatchObject({
      kind: "parent",
      start: Date.parse("2026-10-24T08:00:00Z"),
      end: Date.parse("2026-10-29T10:00:00Z"),
    });
    expect(model.rows.find((row) => row.uuid === "root")).toMatchObject({
      directChildCount: 2,
      totalDescendantCount: 3,
      activityAt: Date.parse("2026-10-30T08:00:00Z"),
    });
    expect(model.rows.find((row) => row.uuid === "root")?.events).toHaveLength(4);
    expect(model.rows.find((row) => row.uuid === "branch")).toMatchObject({
      directChildCount: 1,
      totalDescendantCount: 1,
    });
    expect(model.rows.find((row) => row.uuid === "leaf-a")).toMatchObject({
      directChildCount: 0,
      totalDescendantCount: 0,
    });
    expect(model.start % 86_400_000).toBe(0);
    expect(model.end % 86_400_000).toBe(0);
  });

  test("keeps a parent child-only span when it has fewer than two own status transitions", () => {
    const branch = buildTaskTrackerModel(records).rows.find((row) => row.uuid === "branch");
    expect(branch?.timeline).toMatchObject({
      kind: "parent",
      start: Date.parse("2026-10-27T12:00:00Z"),
      end: Date.parse("2026-10-28T12:00:00Z"),
    });
  });

  test("projects selected tasks to their ancestors and complete subtrees", () => {
    const rows = buildTaskTrackerModel(records).rows;
    expect(projectTaskRows(rows, new Set()).map((row) => row.uuid)).toEqual([
      "root", "leaf-a", "branch", "leaf-b",
    ]);
    expect(projectTaskRows(rows, new Set(["branch"])).map((row) => row.uuid)).toEqual([
      "root", "branch", "leaf-b",
    ]);
    expect(projectTaskRows(rows, new Set(["leaf-a", "branch"])).map((row) => row.uuid)).toEqual([
      "root", "leaf-a", "branch", "leaf-b",
    ]);
  });

  test("folds current fields, removes deleted tasks, and handles arbitrary-depth cycles", () => {
    const deep = Array.from({ length: 8 }, (_, index) => {
      const uuid = `deep-${index}`;
      return [
        event(uuid, "title", `Depth ${index}`, `2026-10-24T00:00:${String(index).padStart(2, "0")}Z`, 100 + index * 2),
        ...(index === 0 ? [] : [event(uuid, "related_uuid", `deep-${index - 1}`, `2026-10-24T00:01:${String(index).padStart(2, "0")}Z`, 101 + index * 2)]),
      ];
    }).flat();
    const extra = [
      event("deep-7", "description", "Current description", "2026-10-24T01:00:00Z", 200),
      event("deep-7", "source", "Current source", "2026-10-24T01:01:00Z", 201),
      event("deleted", "title", "Deleted", "2026-10-24T02:00:00Z", 202),
      event("deleted", "deleted", "1", "2026-10-24T02:01:00Z", 203),
      event("cycle-a", "title", "Cycle A", "2026-10-24T03:00:00Z", 204),
      event("cycle-b", "title", "Cycle B", "2026-10-24T03:01:00Z", 205),
      event("cycle-a", "related_uuid", "cycle-b", "2026-10-24T03:02:00Z", 206),
      event("cycle-b", "related_uuid", "cycle-a", "2026-10-24T03:03:00Z", 207),
    ];
    const model = buildTaskTrackerModel([...deep, ...extra]);

    expect(model.rows.find((row) => row.uuid === "deep-7")).toMatchObject({
      depth: 7,
      description: "Current description",
      parentUuid: "deep-6",
    });
    expect(model.rows.some((row) => row.uuid === "deleted")).toBe(false);
    expect(model.rows.filter((row) => row.uuid.startsWith("cycle-"))).toHaveLength(2);
  });
});

describe("task cloud packing", () => {
  const items = Array.from({ length: 14 }, (_, index) => ({
    id: `DP-${index.toString().padStart(3, "0")}`,
    width: 72 + (index % 4) * 18,
    height: 24 + (index % 3) * 4,
  }));

  test("places rectangles deterministically inside the frame without overlap", () => {
    const first = packTaskCloud(items, { width: 720, height: 240, gap: 6 });
    const second = packTaskCloud(items, { width: 720, height: 240, gap: 6 });
    expect(second).toEqual(first);
    const placed = first.filter((item) => item.placed);
    expect(placed).toHaveLength(items.length);
    for (const item of placed) {
      expect(item.x - item.width / 2).toBeGreaterThanOrEqual(6);
      expect(item.y - item.height / 2).toBeGreaterThanOrEqual(6);
      expect(item.x + item.width / 2).toBeLessThanOrEqual(714);
      expect(item.y + item.height / 2).toBeLessThanOrEqual(234);
    }
    for (let leftIndex = 0; leftIndex < placed.length; leftIndex += 1) {
      for (let rightIndex = leftIndex + 1; rightIndex < placed.length; rightIndex += 1) {
        const left = placed[leftIndex]!;
        const right = placed[rightIndex]!;
        const separated = (
          left.x + left.width / 2 + 6 <= right.x - right.width / 2
          || right.x + right.width / 2 + 6 <= left.x - left.width / 2
          || left.y + left.height / 2 + 6 <= right.y - right.height / 2
          || right.y + right.height / 2 + 6 <= left.y - left.height / 2
        );
        expect(separated).toBe(true);
      }
    }
  });

  test("retains valid previous positions and reports impossible items as unplaced", () => {
    const previous = new Map([[items[0]!.id, { x: 100, y: 100 }]]);
    const packed = packTaskCloud(items.slice(0, 3), { width: 500, height: 220, gap: 6 }, previous);
    expect(packed[0]).toMatchObject({ x: 100, y: 100, placed: true });
    expect(packTaskCloud([{ id: "too-wide", width: 600, height: 30 }], {
      width: 500, height: 220, gap: 6,
    })[0]).toMatchObject({ placed: false });
  });
});

describe("task cloud activity intensity", () => {
  test("uses explicit one-hour, eight-hour, and one-day activity buckets", () => {
    const now = Date.parse("2026-10-30T12:00:00Z");
    const hour = 3_600_000;

    expect(taskActivityOpacity(now, now)).toBe(1);
    expect(taskActivityOpacity(now - hour, now)).toBe(1);
    expect(taskActivityOpacity(now - hour - 1, now)).toBe(0.6);
    expect(taskActivityOpacity(now - 8 * hour, now)).toBe(0.6);
    expect(taskActivityOpacity(now - 8 * hour - 1, now)).toBe(0.4);
    expect(taskActivityOpacity(now - 24 * hour, now)).toBe(0.4);
    expect(taskActivityOpacity(now - 24 * hour - 1, now)).toBe(0.2);
    expect(taskActivityOpacity(now + 86_400_000, now)).toBe(1);
  });

  test("keeps the newest task fully bright when every activity date is old", () => {
    const newestTaskActivity = Date.parse("2020-01-03T12:00:00Z");
    const hour = 3_600_000;

    expect(taskActivityOpacity(newestTaskActivity, newestTaskActivity)).toBe(1);
    expect(taskActivityOpacity(newestTaskActivity - 9 * hour, newestTaskActivity)).toBe(0.4);
    expect(taskActivityOpacity(Number.NaN, newestTaskActivity)).toBe(0.2);
  });
});

describe("floating task tooltips", () => {
  test("formats timeline dates compactly and consistently", () => {
    expect(formatTimelineDate(Date.UTC(2026, 9, 26, 2, 5))).toBe("Oct 26, 02:05");
  });

  test("prefers above, clamps horizontally, and falls below at the viewport top", () => {
    expect(placeFloatingTooltip(
      { left: 0, right: 20, top: 100, bottom: 120 },
      { width: 1000, height: 800 },
      { width: 360, height: 80 },
    )).toEqual({ x: 12, y: 12, placement: "above" });
    expect(placeFloatingTooltip(
      { left: 980, right: 1000, top: 740, bottom: 760 },
      { width: 1000, height: 800 },
      { width: 360, height: 80 },
    )).toEqual({ x: 628, y: 652, placement: "above" });
    expect(placeFloatingTooltip(
      { left: 400, right: 420, top: 10, bottom: 30 },
      { width: 1000, height: 800 },
      { width: 360, height: 80 },
    )).toMatchObject({ y: 38, placement: "below" });
  });
});

describe("TaskTracker split pane", () => {
  test("follows the right edge until the user scrolls back and resumes at the end", () => {
    expect(timelineRightEdge({ scrollWidth: 1200, clientWidth: 500 })).toBe(700);
    expect(isTimelineAtRightEdge({ scrollLeft: 700, scrollWidth: 1200, clientWidth: 500 })).toBe(true);
    expect(isTimelineAtRightEdge({ scrollLeft: 680, scrollWidth: 1200, clientWidth: 500 })).toBe(false);

    render(<TaskTracker records={records} />);
    const timeline = screen.getByTestId("timeline-horizontal-scroll");
    Object.defineProperties(timeline, {
      scrollWidth: { configurable: true, value: 1200 },
      clientWidth: { configurable: true, value: 500 },
    });
    fireEvent.scroll(timeline, { target: { scrollLeft: 460 } });
    expect(timeline.getAttribute("data-follow-current-time")).toBe("false");
    fireEvent.scroll(timeline, { target: { scrollLeft: 700 } });
    expect(timeline.getAttribute("data-follow-current-time")).toBe("true");
    expect(screen.getByTestId("timeline-header").parentElement?.scrollLeft).toBe(700);
  });

  test("uses the page viewport and only one horizontal timeline scroller", () => {
    render(<TaskTracker records={records} />);
    expect(screen.queryByText("Status history")).toBeNull();
    expect(screen.queryByText("Child span")).toBeNull();
    expect(screen.queryByText("Event")).toBeNull();
    expect(screen.queryByTestId("selection-summary")).toBeNull();
    const clearSelection = screen.getByRole("button", { name: "Clear selection" });
    expect(clearSelection.hasAttribute("disabled")).toBe(true);
    expect(clearSelection.classList.contains("dp-clear-selection")).toBe(true);
    expect(screen.getByTestId("current-time-line")).toBeTruthy();
    expect(screen.queryByTestId("tracker-vertical-scroll")).toBeNull();
    const timeline = screen.getByTestId("timeline-horizontal-scroll");
    const timelineHeader = screen.getByTestId("timeline-header");
    expect(timeline.querySelector('[data-testid="timeline-rows"]')).toBeTruthy();
    expect(timeline.closest(".dp-task-tracker")?.querySelectorAll('[data-scroll-sync="timeline"]')).toHaveLength(2);
    fireEvent.scroll(timeline, { target: { scrollLeft: 120 } });
    expect(timelineHeader.parentElement?.scrollLeft).toBe(120);
    expect(screen.getByTestId("tree-pane").getAttribute("data-sticky")).toBe("left");
    expect(screen.getByTestId("tree-header").getAttribute("data-sticky")).toBe("top");
    expect(screen.getByTestId("timeline-header").getAttribute("data-sticky")).toBe("top");
    const headerDays = [...screen.getByTestId("timeline-header").querySelectorAll("[data-day]")]
      .map((element) => element.getAttribute("data-day"));
    const gridDays = [...screen.getAllByTestId("timeline-row")[0]!.querySelectorAll("[data-day]")]
      .map((element) => element.getAttribute("data-day"));
    expect(headerDays.length).toBeGreaterThan(0);
    expect(headerDays).toEqual(gridDays);
  });

  test("renders the recent task cloud, descendant totals, and centered SVG chevrons", () => {
    render(<TaskTracker records={records} />);
    expect(screen.getByTestId("task-cloud")).toBeTruthy();
    expect(screen.getByRole("button", { name: "DP-LEAF2 Durable state", exact: true })).toBeTruthy();

    const rootRow = screen.getAllByTestId("tree-row")[0]!;
    expect(rootRow.querySelector(".dp-subtree-cell")?.textContent?.replaceAll(" ", "")).toBe("1/1/2/3");
    expect(rootRow.querySelectorAll(".dp-subtree-total")).toHaveLength(2);
    expect(rootRow.querySelector('[data-testid="tree-chevron"]')).toBeTruthy();

    const cloud = screen.getByTestId("task-cloud-layout");
    expect(cloud.getAttribute("data-layout")).toBe("spiral-pack");
    const positions = [...cloud.querySelectorAll("button")].map((button) => (
      `${button.getAttribute("data-cloud-x")}/${button.getAttribute("data-cloud-y")}`
    ));
    expect(new Set(positions).size).toBe(4);
  });

  test("can hide and restore the recent task cloud", () => {
    render(<TaskTracker records={records} />);

    fireEvent.click(screen.getByRole("button", { name: "Hide recently changed tasks" }));
    expect(screen.queryByTestId("task-cloud-layout")).toBeNull();
    expect(screen.getByRole("button", { name: "Show recently changed tasks" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Show recently changed tasks" }));
    expect(screen.getByTestId("task-cloud-layout")).toBeTruthy();
  });

  test("maps descendants to cloud size and recent activity to intensity", () => {
    render(<TaskTracker records={records} />);
    expect(screen.getByText("Size = descendants · intensity = activity")).toBeTruthy();
    const parent = screen.getByRole("button", {
      name: "DP-ROOT1 Release with a deliberately long title",
    });
    const recentLeaf = screen.getByRole("button", { name: "DP-LEAF1 Selection model" });
    expect(Number.parseFloat(parent.style.fontSize)).toBeGreaterThan(Number.parseFloat(recentLeaf.style.fontSize));
    expect(Number.parseFloat(parent.style.opacity)).toBe(1);
    expect(Number.parseFloat(recentLeaf.style.opacity)).toBe(0.4);
    const intensities = [...screen.getByTestId("task-cloud-layout").querySelectorAll("button")]
      .map((button) => Number.parseFloat((button as HTMLButtonElement).style.opacity));
    expect(intensities.every((opacity) => [1, 0.6, 0.4, 0.2].includes(opacity))).toBe(true);
    expect(screen.getByTestId("task-cloud-layout").getAttribute("data-cloud-gap")).toBe("4");
  });

  test("cloud selection filters both tree and timeline to ancestors and the selected subtree", () => {
    render(<TaskTracker records={records} />);
    const branch = screen.getByRole("button", { name: "DP-BRAN1 Execution engine" });

    fireEvent.click(branch);
    expect(branch.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "Clear selection" }).hasAttribute("disabled")).toBe(false);
    expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-BRAN1", "DP-LEAF2",
    ]);
    expect(screen.getAllByTestId("timeline-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-BRAN1", "DP-LEAF2",
    ]);
    expect(document.querySelector('[data-testid="tree-row"][data-task-id="DP-BRAN1"]')?.classList.contains("is-cloud-selected")).toBe(true);
    expect(document.querySelector('[data-testid="timeline-row"][data-task-id="DP-BRAN1"]')?.classList.contains("is-cloud-selected")).toBe(true);
    expect(document.querySelector('[data-testid="tree-row"][data-task-id="DP-ROOT1"]')?.classList.contains("is-cloud-selected")).toBe(false);
    expect(document.querySelector('[data-testid="tree-row"][data-task-id="DP-LEAF2"]')?.classList.contains("is-cloud-selected")).toBe(false);

    fireEvent.click(branch);
    expect(screen.getAllByTestId("tree-row")).toHaveLength(4);
    expect(screen.getByRole("button", { name: "Clear selection" }).hasAttribute("disabled")).toBe(true);
  });

  test("multiple cloud selections add branches and highlight only selected task rows", () => {
    render(<TaskTracker records={records} />);
    fireEvent.click(screen.getByRole("button", { name: "DP-LEAF1 Selection model" }));
    fireEvent.click(screen.getByRole("button", { name: "DP-BRAN1 Execution engine" }));

    expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-LEAF1", "DP-BRAN1", "DP-LEAF2",
    ]);
    expect(screen.getAllByTestId("tree-row").filter((row) => row.classList.contains("is-cloud-selected")))
      .toHaveLength(2);
    expect(screen.getAllByTestId("timeline-row").filter((row) => row.classList.contains("is-cloud-selected")))
      .toHaveLength(2);
    expect(document.querySelector('[data-testid="tree-row"][data-task-id="DP-LEAF1"]')?.classList.contains("is-cloud-selected")).toBe(true);
    expect(document.querySelector('[data-testid="tree-row"][data-task-id="DP-BRAN1"]')?.classList.contains("is-cloud-selected")).toBe(true);
  });

  test("restores a complete parent subtree when the parent is reselected after its child", () => {
    render(<TaskTracker records={records} />);
    const parent = screen.getByRole("button", { name: "DP-ROOT1 Release with a deliberately long title" });
    const child = screen.getByRole("button", { name: "DP-LEAF1 Selection model" });

    fireEvent.click(parent);
    expect(screen.getAllByTestId("tree-row")).toHaveLength(4);
    fireEvent.click(child);
    fireEvent.click(parent);
    expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-LEAF1",
    ]);

    fireEvent.click(parent);
    expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-LEAF1", "DP-BRAN1", "DP-LEAF2",
    ]);
  });

  test("opens full task details only from the title without changing selection", () => {
    const describedRecords = [...records, event(
      "leaf-a",
      "description",
      "Investigate the projection model.\nPreserve every ancestor.",
      "2026-10-30T09:00:00Z",
      17,
    )];
    render(<TaskTracker records={describedRecords} />);

    fireEvent.click(screen.getByRole("button", { name: "Collapse Release with a deliberately long title" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expand Release with a deliberately long title" }));

    fireEvent.click(screen.getByRole("button", { name: "Open details for DP-LEAF1 Selection model" }));
    const dialog = screen.getByRole("dialog", { name: "DP-LEAF1 Selection model" });
    expect(dialog.textContent).toContain("Investigate the projection model.");
    expect(dialog.textContent).toContain("Preserve every ancestor.");
    expect(dialog.textContent).toContain("Verified");
    expect(screen.getByRole("button", { name: "Clear selection" }).hasAttribute("disabled")).toBe(true);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("shows a fallback when the selected task has no description", () => {
    render(<TaskTracker records={records} />);
    const title = screen.getByRole("button", { name: "Open details for DP-LEAF2 Durable state" });
    fireEvent.click(title);
    expect(screen.getByRole("dialog", { name: "DP-LEAF2 Durable state" }).textContent)
      .toContain("No description provided.");
    fireEvent.click(screen.getByRole("button", { name: "Close task details" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("toggles cloud-equivalent selection from a task ID without opening details", () => {
    render(<TaskTracker records={records} />);
    const taskId = screen.getByRole("button", { name: "Select DP-BRAN1 Execution engine" });

    fireEvent.click(taskId);
    expect(taskId.getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getAllByTestId("tree-row").map((row) => row.getAttribute("data-task-id"))).toEqual([
      "DP-ROOT1", "DP-BRAN1", "DP-LEAF2",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Select DP-BRAN1 Execution engine" }));
    expect(screen.getAllByTestId("tree-row")).toHaveLength(4);
  });

  test("provides rich hover content for tree rows, bars, and events", () => {
    render(<TaskTracker records={records} />);
    const tooltip = screen.getByTestId("floating-tooltip") as HTMLDivElement;
    expect(tooltip.hidden).toBe(true);
    const rootTreeRow = document.querySelector('[data-testid="tree-row"][data-task-id="DP-ROOT1"]');
    const rootRepresentations = document.querySelectorAll('[data-task-uuid="root"]');
    expect(rootRepresentations).toHaveLength(3);
    expect(rootTreeRow?.getAttribute("data-tooltip")).toBe(
      "DP-ROOT1 · Release with a deliberately long title",
    );

    const rootTimeline = document.querySelector('[data-testid="timeline-row"][data-task-id="DP-ROOT1"]');
    expect(rootTimeline?.querySelector(".dp-parent-bar")?.getAttribute("data-tooltip")).toContain(
      "DP-ROOT1 · Release with a deliberately long title\nTask and child span",
    );
    const leafTimeline = document.querySelector('[data-testid="timeline-row"][data-task-id="DP-LEAF1"]');
    expect(leafTimeline?.querySelector(".dp-status-segment")?.getAttribute("data-tooltip")).toContain(
      "DP-LEAF1 · Selection model\nNot started",
    );
    expect(leafTimeline?.querySelector(".dp-event-tick")?.getAttribute("data-tooltip")).toContain(
      "DP-LEAF1 · Selection model\ntitle · Selection model",
    );

    fireEvent.pointerEnter(rootTreeRow!);
    rootRepresentations.forEach((element) => expect(element.classList.contains("is-task-hovered")).toBe(true));
    expect(tooltip.hidden).toBe(false);
    expect(tooltip.textContent).toBe("DP-ROOT1 · Release with a deliberately long title");
    fireEvent.pointerLeave(rootTreeRow!);
    rootRepresentations.forEach((element) => expect(element.classList.contains("is-task-hovered")).toBe(false));
    expect(tooltip.hidden).toBe(true);
    expect(screen.getByTestId("floating-tooltip")).toBe(tooltip);
  });

  test("renders matching row indices and keeps fixed columns while resizing only Task", () => {
    render(<TaskTracker records={records} />);
    const treeRows = screen.getAllByTestId("tree-row");
    const timelineRows = screen.getAllByTestId("timeline-row");
    expect(treeRows.map((row) => row.dataset.rowIndex)).toEqual(
      timelineRows.map((row) => row.dataset.rowIndex),
    );

    const tracker = screen.getByTestId("task-tracker");
    const statusBefore = tracker.style.getPropertyValue("--status-column-width");
    const subtreeBefore = tracker.style.getPropertyValue("--subtree-column-width");
    const taskBefore = tracker.style.getPropertyValue("--task-column-width");
    expect(statusBefore).toBe("68px");
    fireEvent.keyDown(screen.getByRole("separator", { name: "Resize task tree" }), { key: "ArrowRight" });
    expect(tracker.style.getPropertyValue("--task-column-width")).not.toBe(taskBefore);
    expect(tracker.style.getPropertyValue("--status-column-width")).toBe(statusBefore);
    expect(tracker.style.getPropertyValue("--subtree-column-width")).toBe(subtreeBefore);
    expect(screen.getByTestId("tree-pane").querySelector(".dp-task-title")?.textContent).toBe(
      "Release with a deliberately long title",
    );
  });

  test("collapses descendants without breaking row alignment", () => {
    render(<TaskTracker records={records} />);
    fireEvent.click(screen.getByRole("button", { name: "Collapse Release with a deliberately long title" }));
    expect(screen.getAllByTestId("tree-row")).toHaveLength(1);
    expect(screen.getAllByTestId("timeline-row")).toHaveLength(1);
  });
});
