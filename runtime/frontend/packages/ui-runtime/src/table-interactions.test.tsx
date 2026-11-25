// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
});

test("shows controlled modes and opens a cell's disclosure in one action", async () => {
  const selected = { $eq: [{ $context: ["search", "field"] }, "qty"] };
  const effective = { $eq: [{ $context: ["search", "level"] }, "effective"] };
  const resource = {
    id: "interactions",
    queries: {},
    routes: { version: 1, root: { id: "home", interface: "main", search: {
      field: { type: "string", default: "" },
      level: { type: "enum", values: ["effective", "raw"], default: "effective" },
    } } },
    interfaces: { main: { root: "main", elements: {
      main: { type: "Main", props: {}, children: ["toolbar", "table", "details", "region"] },
      toolbar: { type: "Toolbar", props: { label: "Table controls" }, children: ["group"] },
      group: { type: "ActionGroup", props: { label: "Level" }, children: ["effective", "raw"] },
      effective: { type: "ActionButton", props: { label: "Effective", pressed: effective, action: { type: "updateSearch", set: { level: "effective" } } }, children: [] },
      raw: { type: "ActionButton", props: { label: "Raw", disabled: selected, pressed: { $eq: [{ $context: ["search", "level"] }, "raw"] }, action: { type: "updateSearch", set: { level: "raw" } } }, children: [] },
      table: { type: "Table", props: { density: "compact" }, children: ["body"] },
      body: { type: "TableBody", props: {}, children: ["rows"] },
      rows: { type: "ForEach", props: { items: { $if: [selected, [{ id: "selected" }], [{ id: "unselected" }]] }, as: "rowState", itemKey: ["id"] }, children: ["row"] },
      row: { type: "TableRow", props: { selected }, children: ["cell"] },
      cell: { type: "TableCell", props: { value: 12, selected, expanded: selected, focusKey: ["record-1", "qty"], actionLabel: "History of quantity", action: { type: "updateSearch", set: { field: "qty" } } }, children: [] },
      details: { type: "Details", props: { label: "Versions", open: selected, onToggle: { type: "updateSearch", set: { field: { $if: [selected, "", "qty"] } } } }, children: ["content"] },
      content: { type: "Text", props: { value: "version" }, children: [] },
      region: { type: "ForEach", props: { items: { $if: [selected, [1], []] }, as: "show" }, children: ["historyCard"] },
      historyCard: { type: "Card", props: { title: "Quantity history", focusOnMount: true }, children: ["close"] },
      close: { type: "ActionButton", props: { label: "Close quantity history", action: { type: "updateSearch", remove: ["field"] } }, children: [] },
    } } },
  } as unknown as CompiledResource;
  render(<ResourceRenderer resource={resource} />);
  expect(screen.getByRole("group", { name: "Table controls" })).toBeTruthy();
  expect(screen.getByRole("group", { name: "Level" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Effective" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Raw" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Raw" }).getAttribute("aria-pressed")).toBe("true"));
  expect(screen.getByRole("table").classList.contains("dp-table-compact")).toBe(true);
  const cell = screen.getByRole("button", { name: "History of quantity" });
  expect(cell.textContent).toContain("12");
  expect(cell.getAttribute("aria-expanded")).toBe("false");
  cell.focus();
  fireEvent.click(cell);
  await waitFor(() => expect(screen.getByRole("row").dataset.selected).toBe("true"));
  expect(cell.isConnected).toBe(false);
  expect(screen.getByRole("button", { name: "History of quantity" }).getAttribute("aria-expanded")).toBe("true");
  expect((screen.getByRole("button", { name: "Raw" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText("Versions").closest("details")?.open).toBe(true);
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Quantity history" })));
  const close = screen.getByRole("button", { name: "Close quantity history" });
  close.focus();
  fireEvent.click(close);
  await waitFor(() => expect(screen.getByText("Versions").closest("details")?.open).toBe(false));
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "History of quantity" })));
  expect(screen.getByRole("button", { name: "History of quantity" }).getAttribute("aria-expanded")).toBe("false");
  window.history.back();
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Quantity history" })));
});
