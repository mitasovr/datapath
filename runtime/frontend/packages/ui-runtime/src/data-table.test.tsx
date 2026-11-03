// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const rows = [
  { uuid: "task/1", title: "First", url: "https://example.com/first" },
  { uuid: "task 2", title: "Second", url: "https://example.com/second" },
];

function tableResource(rowAction: boolean): CompiledResource {
  const props: Record<string, unknown> = {
    source: "graphql",
    queryId: "tasks",
    endpoint: "/graphql",
    variables: { groupId: { $context: ["parameters", "groupId"] } },
    resultPath: ["data", "tasks"],
    columns: [
      { field: "title", label: "Title" },
      { field: "url", label: "Link", format: "link" },
    ],
  };
  if (rowAction) {
    props.rowAction = {
      type: "navigate",
      to: {
        route: "details",
        params: { todoId: { $context: ["row", "uuid"] } },
        search: {
          group: { $context: ["parameters", "groupId"] },
          index: { $context: ["rowIndex"] },
          resource: { $context: ["resource", "id"] },
          route: { $context: ["route", "id"] },
          title: { $context: ["row", "title"] },
        },
      },
    };
  }
  return {
    id: "todos",
    queries: { tasks: { id: "tasks", document: "query Tasks { tasks { uuid title url } }" } },
    visualizations: {},
    routes: {
      version: 1,
      root: {
        id: "root",
        children: [
          { id: "list", path: "groups/:groupId", interface: "table" },
          { id: "details", path: "todos/:todoId", interface: "details" },
        ],
      },
    },
    interface: { root: "table", elements: {} },
    interfaces: {
      table: {
        root: "table",
        elements: {
          table: { type: "DataTable", props, children: [] },
        },
      },
      details: {
        root: "card",
        elements: {
          card: { type: "Card", props: { title: "Todo details" }, children: [] },
        },
      },
    },
  };
}

function selectableTableResource(): CompiledResource {
  const resource = tableResource(false);
  const list = resource.routes!.root.children![0]!;
  list.search = { task: { type: "string", allowEmpty: false } };
  const details = resource.routes!.root.children![1]!;
  details.children = [{ id: "edit", path: "edit", interface: "edit" }];
  resource.interfaces!.edit = {
    root: "card",
    elements: { card: { type: "Card", props: { title: "Edit todo" }, children: [] } },
  };
  const props = resource.interfaces!.table!.elements.table!.props;
  props.rowSelection = { parameter: "task", valueField: "uuid" };
  props.rowActions = [{
    label: "Edit",
    action: {
      type: "navigate",
      to: { route: "edit", params: { todoId: { $context: ["row", "uuid"] } } },
    },
  }];
  return resource;
}

function stubRows(value: Array<Record<string, unknown>> = rows) {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    status: 200,
    json: () => Promise.resolve({ data: { tasks: value } }),
  } as Response)));
}

async function renderTable(resource = tableResource(true)) {
  window.history.replaceState(null, "", "/groups/group%201");
  render(<ResourceRenderer resource={resource} />);
  await screen.findByText("First");
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("DataTable rowAction", () => {
  test("materializes GraphQL variables from the route context", async () => {
    stubRows();
    await renderTable();

    const request = vi.mocked(fetch).mock.calls[0]?.[1];
    expect(JSON.parse(String(request?.body))).toMatchObject({
      variables: { groupId: "group 1" },
    });
  });

  test("refetches rows only when a bound page parameter changes", async () => {
    const value = tableResource(false);
    const listRoute = value.routes!.root.children![0]!;
    listRoute.search = {
      interval: { type: "enum", values: ["1h", "24h"] },
      view: { type: "enum", values: ["list", "compact"] },
    };
    value.interfaces!.table!.elements.table!.props.parameterBindings = { interval: "interval" };
    const fetchMock = vi.fn(() => Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ data: { tasks: rows } }),
    } as Response));
    vi.stubGlobal("fetch", fetchMock);
    window.history.replaceState(null, "", "/groups/group-1?interval=1h&view=list");
    render(<ResourceRenderer resource={value} />);
    await screen.findByText("First");
    expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body)).variables.interval).toBe("1h");

    window.history.pushState(null, "", "/groups/group-1?interval=1h&view=compact");
    fireEvent.popState(window);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    window.history.pushState(null, "", "/groups/group-1?interval=24h&view=compact");
    fireEvent.popState(window);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(JSON.parse(String(fetchMock.mock.calls[1]?.[1]?.body)).variables.interval).toBe("24h");
  });

  test.each([
    ["First", "/todos/task%2F1", "0"],
    ["Second", "/todos/task%202", "1"],
  ])("dispatches the complete row context when clicking %s", async (title, pathname, index) => {
    stubRows();
    await renderTable();

    fireEvent.click(screen.getByText(title).closest("tr")!);

    expect(window.location.pathname).toBe(pathname);
    expect(Object.fromEntries(new URLSearchParams(window.location.search))).toEqual({
      group: "group 1",
      index,
      resource: "todos",
      route: "list",
      title,
    });
    expect(screen.getByRole("heading", { name: "Todo details" })).toBeTruthy();
  });

  test.each(["Enter", " "])("activates a focused row with %j", async (key) => {
    stubRows();
    await renderTable();
    const row = screen.getByText("First").closest("tr")!;

    const result = fireEvent.keyDown(row, { key });

    if (key === " ") expect(result).toBe(false);
    expect(window.location.pathname).toBe("/todos/task%2F1");
  });

  test("does not activate the row from an interactive cell descendant", async () => {
    stubRows();
    await renderTable();
    const link = screen.getAllByRole("link", { name: "Open" })[0]!;
    link.addEventListener("click", (event) => event.preventDefault());

    fireEvent.click(link);
    fireEvent.keyDown(link, { key: "Enter" });

    expect(window.location.pathname).toBe("/groups/group%201");
  });

  test("warns, reports the resolver error, and leaves the URL unchanged", async () => {
    stubRows([{ title: "First", url: "https://example.com/first" }]);
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    await renderTable();

    fireEvent.click(screen.getByText("First").closest("tr")!);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("uuid");
    expect(warning).toHaveBeenCalledOnce();
    expect(warning.mock.calls[0]?.[0]).toContain('["row","uuid"]');
    expect(window.location.pathname).toBe("/groups/group%201");
  });

  test("adds keyboard semantics only when rowAction is declared", async () => {
    stubRows();
    await renderTable();
    const actionable = screen.getByText("First").closest("tr")!;
    expect(actionable.tabIndex).toBe(0);
    expect(actionable.classList.contains("dp-table-row-action")).toBe(true);
    expect(actionable.getAttribute("aria-description")).toContain("Enter or Space");

    cleanup();
    stubRows();
    await renderTable(tableResource(false));
    const passive = screen.getByText("First").closest("tr")!;
    expect(passive.getAttribute("tabindex")).toBeNull();
    expect(passive.getAttribute("aria-description")).toBeNull();
    expect(passive.classList.contains("dp-table-row-action")).toBe(false);
    fireEvent.click(passive);
    await waitFor(() => expect(window.location.pathname).toBe("/groups/group%201"));
  });
});

describe("DataTable row selection and actions menu", () => {
  test("selects and highlights a row through URL state", async () => {
    stubRows();
    window.history.replaceState(null, "", "/groups/group%201?task=task%2F1&foreign=keep");
    render(<ResourceRenderer resource={selectableTableResource()} />);
    await screen.findByText("First");

    const first = screen.getByText("First").closest("tr")!;
    const second = screen.getByText("Second").closest("tr")!;
    expect(first.getAttribute("aria-selected")).toBe("true");
    expect(first.classList.contains("is-selected")).toBe(true);

    fireEvent.click(second);

    await waitFor(() => expect(new URLSearchParams(window.location.search).get("task")).toBe("task 2"));
    expect(new URLSearchParams(window.location.search).get("foreign")).toBe("keep");
    expect(second.getAttribute("aria-selected")).toBe("true");
    expect(first.getAttribute("aria-selected")).toBe("false");
  });

  test.each(["Enter", " "])("selects a focused row with %j", async (key) => {
    stubRows();
    await renderTable(selectableTableResource());
    const row = screen.getByText("First").closest("tr")!;

    fireEvent.keyDown(row, { key });

    await waitFor(() => expect(new URLSearchParams(window.location.search).get("task")).toBe("task/1"));
  });

  test("opens Edit from the row actions menu without selecting the row", async () => {
    stubRows();
    await renderTable(selectableTableResource());

    fireEvent.click(screen.getAllByRole("button", { name: "Actions for First" })[0]!);
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit" }));

    expect(window.location.pathname).toBe("/todos/task%2F1/edit");
    expect(new URLSearchParams(window.location.search).has("task")).toBe(false);
  });

  test("reacts to external navigation by moving the highlight", async () => {
    stubRows();
    await renderTable(selectableTableResource());
    window.history.pushState(null, "", "/groups/group%201?task=task%202");
    fireEvent.popState(window);

    await waitFor(() => expect(screen.getByText("Second").closest("tr")!.getAttribute("aria-selected")).toBe("true"));
  });
});
