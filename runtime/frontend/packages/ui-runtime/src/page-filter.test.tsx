// @vitest-environment happy-dom

import { afterEach, expect, test } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const options = [
  { value: "1h", label: "Last hour" },
  { value: "24h", label: "Last day" },
];

function resource(): CompiledResource {
  return {
    id: "filters",
    queries: {},

    interface: { root: "main", elements: {} },
    interfaces: {
      filters: {
        root: "main",
        elements: {
          main: {
            type: "Main",
            props: {},
            children: ["text", "interval", "interval-copy", "tags", "archived", "day", "range"],
          },
          text: {
            type: "PageFilter",
            props: { control: "text", parameter: "query", label: "Search", history: "replace", clearable: true },
            children: [],
          },
          interval: {
            type: "PageFilter",
            props: { control: "select", parameter: "interval", label: "Interval", options, clearable: true },
            children: [],
          },
          "interval-copy": {
            type: "PageFilter",
            props: { control: "select", parameter: "interval", label: "Interval copy", options },
            children: [],
          },
          tags: {
            type: "PageFilter",
            props: {
              control: "multi-select",
              parameter: "tags",
              label: "Tags",
              options: [
                { value: "backend", label: "Backend" },
                { value: "urgent", label: "Urgent" },
                { value: "frontend", label: "Frontend" },
              ],
            },
            children: [],
          },
          archived: {
            type: "PageFilter",
            props: { control: "boolean", parameter: "archived", label: "Include archived" },
            children: [],
          },
          day: {
            type: "PageFilter",
            props: { control: "date", parameter: "day", label: "Day", clearable: true },
            children: [],
          },
          range: {
            type: "PageDateRangeFilter",
            props: {
              label: "Created",
              startParameter: "createdFrom",
              endParameter: "createdTo",
              clearable: true,
            },
            children: [],
          },
        },
      },
    },
    routes: {
      version: 1,
      root: {
        id: "filters",
        path: "filters",
        interface: "filters",
        search: {
          query: { type: "string", allowEmpty: false },
          interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
          tags: { type: "array", items: { type: "string", allowEmpty: false } },
          archived: { type: "boolean", default: false },
          day: { type: "string", allowEmpty: false },
          createdFrom: { type: "string", allowEmpty: false },
          createdTo: { type: "string", allowEmpty: false },
        },
      },
    },
  };
}

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
});

test("initializes every controlled filter from a direct URL", () => {
  window.history.replaceState(
    null,
    "",
    "/filters?query=router&interval=1h&tags=backend&tags=urgent&archived=true&day=2026-11-03&createdFrom=2026-11-01&createdTo=2026-11-03",
  );
  render(<ResourceRenderer resource={resource()} />);

  expect((screen.getByLabelText("Search") as HTMLInputElement).value).toBe("router");
  expect((screen.getByLabelText("Interval") as HTMLSelectElement).value).toBe("1h");
  expect((screen.getByLabelText("Interval copy") as HTMLSelectElement).value).toBe("1h");
  expect([...(screen.getByLabelText("Tags") as HTMLSelectElement).selectedOptions].map((item) => item.value))
    .toEqual(["backend", "urgent"]);
  expect((screen.getByLabelText("Include archived") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("Day") as HTMLInputElement).value).toBe("2026-11-03");
  expect((screen.getByLabelText("Created from") as HTMLInputElement).value).toBe("2026-11-01");
  expect((screen.getByLabelText("Created to") as HTMLInputElement).value).toBe("2026-11-03");
});

test("updates the URL and every control bound to the same parameter", async () => {
  window.history.replaceState(null, "", "/filters?interval=1h&foreign=keep&foreign=twice");
  render(<ResourceRenderer resource={resource()} />);

  fireEvent.change(screen.getByLabelText("Interval"), { target: { value: "24h" } });

  await waitFor(() => expect((screen.getByLabelText("Interval copy") as HTMLSelectElement).value).toBe("24h"));
  expect(new URLSearchParams(window.location.search).get("interval")).toBe("24h");
  expect(new URLSearchParams(window.location.search).getAll("foreign")).toEqual(["keep", "twice"]);
});

test("writes repeated values", async () => {
  window.history.replaceState(null, "", "/filters?tags=backend");
  render(<ResourceRenderer resource={resource()} />);
  const tags = screen.getByLabelText("Tags") as HTMLSelectElement;
  tags.options[0]!.selected = false;
  tags.options[1]!.selected = true;
  tags.options[2]!.selected = true;

  fireEvent.change(tags);
  await waitFor(() => expect(new URLSearchParams(window.location.search).getAll("tags"))
    .toEqual(["urgent", "frontend"]));
  await waitFor(() => expect([...tags.selectedOptions].map((item) => item.value))
    .toEqual(["urgent", "frontend"]));
});

test("clears optional scalar and date-range values without a local fallback", async () => {
  window.history.replaceState(null, "", "/filters?query=router&createdFrom=2026-11-01&createdTo=2026-11-03");
  render(<ResourceRenderer resource={resource()} />);

  fireEvent.click(screen.getByRole("button", { name: "Clear Search" }));
  fireEvent.change(screen.getByLabelText("Created from"), { target: { value: "" } });

  await waitFor(() => {
    const search = new URLSearchParams(window.location.search);
    expect(search.has("query")).toBe(false);
    expect(search.has("createdFrom")).toBe(false);
    expect(search.get("createdTo")).toBe("2026-11-03");
  });
  expect((screen.getByLabelText("Search") as HTMLInputElement).value).toBe("");
  expect((screen.getByLabelText("Created from") as HTMLInputElement).value).toBe("");
});

test("honors labels and disabled state", () => {
  const value = resource();
  value.interfaces!.filters!.elements.text!.props.disabled = true;
  window.history.replaceState(null, "", "/filters");
  render(<ResourceRenderer resource={value} />);

  expect((screen.getByLabelText("Search") as HTMLInputElement).disabled).toBe(true);
  expect(screen.getByRole("button", { name: "Clear Search" }).hasAttribute("disabled")).toBe(true);
});

test("uses the shared default policy and reports incompatible declarations", () => {
  window.history.replaceState(null, "", "/filters?interval=unsupported");
  const value = resource();
  value.interfaces!.filters!.elements.text!.props.parameter = "archived";
  render(<ResourceRenderer resource={value} />);

  expect((screen.getByLabelText("Interval") as HTMLSelectElement).value).toBe("24h");
  expect(screen.getByRole("alert").textContent).toContain('"archived" must be string');
});

test("shows only active filters and removes them independently", async () => {
  window.history.replaceState(null, "", "/filters?query=router&day=2026-11-03&other=keep");
  const spec = resource();
  const elements = spec.interfaces!.filters.elements;
  elements.main.children.push("active");
  elements.active = {
    type: "ActiveFilters",
    props: {
      label: "Active filters",
      removeLabel: "Remove",
      clearLabel: "Clear all",
      filters: [
        { parameter: "query", label: "Search" },
        { parameter: "day", label: "Day" },
        { parameter: "createdFrom", label: "Created from" },
      ],
    },
    children: [],
  };
  render(<ResourceRenderer resource={spec} />);

  const search = screen.getByRole("button", { name: "Remove Search: router" });
  expect(screen.getByRole("button", { name: "Remove Day: 2026-11-03" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Remove Created from/ })).toBeNull();
  fireEvent.click(search);
  await waitFor(() => expect(window.location.search).toBe("?day=2026-11-03&other=keep"));
  expect(screen.queryByRole("button", { name: /Remove Search/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Clear all" }));
  await waitFor(() => expect(window.location.search).toBe("?other=keep"));
  expect(screen.queryByRole("group", { name: "Active filters" })).toBeNull();
});
