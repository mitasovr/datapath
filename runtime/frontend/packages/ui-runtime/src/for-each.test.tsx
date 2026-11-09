// @vitest-environment happy-dom

import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

function resource(elements: Record<string, unknown>, root = "list"): CompiledResource {
  return {
    id: "foreach",
    queries: {},

    interface: { root, elements } as CompiledResource["interface"],
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test("repeats children for object items and publishes item and index aliases", () => {
  render(<ResourceRenderer resource={resource({
    list: {
      type: "ForEach",
      props: {
        items: [{ uuid: "1", title: "First" }, { uuid: "2", title: "Second" }],
        as: "todo",
        indexAs: "todoIndex",
        itemKey: ["uuid"],
      },
      children: ["title", "index"],
    },
    title: { type: "Text", props: { value: { $context: ["todo", "title"] } }, children: [] },
    index: { type: "Text", props: { value: { $context: ["todoIndex"] } }, children: [] },
  })} />);

  expect(screen.getByText("First")).toBeTruthy();
  expect(screen.getByText("Second")).toBeTruthy();
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.getByText("1")).toBeTruthy();
});

test("supports primitive items and renders nothing for an empty array", () => {
  const { rerender } = render(<ResourceRenderer resource={resource({
    list: { type: "ForEach", props: { items: ["alpha", "beta"], as: "item" }, children: ["value"] },
    value: { type: "Text", props: { value: { $context: ["item"] } }, children: [] },
  })} />);

  expect(screen.getByText("alpha")).toBeTruthy();
  expect(screen.getByText("beta")).toBeTruthy();

  rerender(<ResourceRenderer resource={resource({
    list: { type: "ForEach", props: { items: [], as: "item" }, children: ["value"] },
    value: { type: "Text", props: { value: { $context: ["item"] } }, children: [] },
  })} />);
  expect(screen.queryByText("alpha")).toBeNull();
  expect(screen.queryByText("beta")).toBeNull();
});

test("preserves outer aliases in nested loops", () => {
  render(<ResourceRenderer resource={resource({
    groups: {
      type: "ForEach",
      props: { items: [{ name: "A", values: ["one", "two"] }], as: "group" },
      children: ["groupName", "values"],
    },
    groupName: { type: "Text", props: { value: { $context: ["group", "name"] } }, children: [] },
    values: {
      type: "ForEach",
      props: { items: { $context: ["group", "values"] }, as: "value" },
      children: ["value"],
    },
    value: { type: "Text", props: { value: { $context: ["value"] } }, children: [] },
  }, "groups")} />);

  expect(screen.getByText("A")).toBeTruthy();
  expect(screen.getByText("one")).toBeTruthy();
  expect(screen.getByText("two")).toBeTruthy();
});

test("reports non-array items and warns before falling back from an invalid itemKey", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const { rerender } = render(<ResourceRenderer resource={resource({
    list: { type: "ForEach", props: { items: { title: "Not an array" }, as: "item" }, children: [] },
  })} />);
  expect(screen.getByRole("alert").textContent).toContain("must resolve to an array");

  rerender(<ResourceRenderer resource={resource({
    list: {
      type: "ForEach",
      props: { items: [{ title: "First" }], as: "item", itemKey: ["uuid"] },
      children: ["title"],
    },
    title: { type: "Text", props: { value: { $context: ["item", "title"] } }, children: [] },
  })} />);
  expect(screen.getByText("First")).toBeTruthy();
  expect(warn).toHaveBeenCalledWith(expect.stringContaining("itemKey uuid"));
});

test("publishes the safe project resource catalog and navigates by resource id", async () => {
  const navigateResource = vi.fn();
  const current = resource({
    list: {
      type: "ForEach",
      props: { items: { $context: ["resources"] }, as: "module", itemKey: ["id"] },
      children: ["id", "open"],
    },
    id: { type: "Text", props: { value: { $context: ["module", "id"] } }, children: [] },
    open: {
      type: "NavigationItem",
      props: {
        label: "Open",
        action: { type: "navigate", to: { resource: { $context: ["module", "id"] } } },
      },
      children: [],
    },
  });
  const target = { ...resource({}), id: "reports" };
  render(<ResourceRenderer
    resource={current}
    resources={{ foreach: current, reports: target }}
    projectResources={[
      { id: "foreach", isDefault: true },
      { id: "reports", isDefault: false },
    ]}
    navigateResource={navigateResource}
  />);

  expect(screen.getByText("foreach")).toBeTruthy();
  expect(screen.getByText("reports")).toBeTruthy();
  fireEvent.click(screen.getAllByRole("button", { name: "Open" })[1]!);
  await vi.waitFor(() => {
    expect(navigateResource).toHaveBeenCalledWith("reports", "/", "push");
  });
});

test("filters rows by exact value and array membership", () => {
  render(<ResourceRenderer resource={resource({
    list: {
      type: "ForEach",
      props: {
        items: [
          { title: "Fuel in EUR", currency: "EUR", tags: ["Fuel", "Travel"] },
          { title: "Fuel in USD", currency: "USD", tags: ["Fuel"] },
          { title: "Fuel delivery", currency: "EUR", tags: ["Fuel delivery"] },
        ],
        as: "row",
        filters: [
          { field: "currency", value: "EUR" },
          { field: "tags", value: "Fuel", match: "includes" },
          { field: "unused", value: "" },
        ],
      },
      children: ["title"],
    },
    title: { type: "Text", props: { value: { $context: ["row", "title"] } }, children: [] },
  })} />);
  expect(screen.getByText("Fuel in EUR")).toBeTruthy();
  expect(screen.queryByText("Fuel in USD")).toBeNull();
  expect(screen.queryByText("Fuel delivery")).toBeNull();
});
