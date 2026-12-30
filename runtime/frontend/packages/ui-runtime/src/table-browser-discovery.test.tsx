// @vitest-environment happy-dom
import React from "react";
import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { providersFor } from "../../../../../examples/basic/table_browser/ui/providers";
import { Browser } from "../../../../../examples/basic/table_browser/ui/browser";

beforeEach(() => {
  Object.defineProperty(window, "resourcePath", {
    configurable: true, get: () => window.location.pathname.replace(/^\/tables(?=\/|$)/, "") || "/",
  });
});

afterEach(() => {
  Reflect.deleteProperty(window, "resourcePath");
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null,"","/");
});

const providers = ["alpha","beta"].map(id => ({
  id, document:id, catalogDocument:"catalog "+id, catalogHasParent:true,
}));

test("rejects unknown providers without querying a fallback", () => {
  window.history.replaceState(null,"","/tables/sources/missing/table");
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  render(<Browser providers={providers}/>);
  expect(screen.getByRole("alert").textContent).toContain("missing");
  expect(request).not.toHaveBeenCalled();
});

test("supports a project without grants", () => {
  render(<Browser providers={[]}/>);
  expect(screen.getByText("No tables are published.")).toBeTruthy();
});

test("loads one catalog level at a time and restores expanded branches from the URL", async () => {
  const provider = "alpha";
  const request = vi.fn(async (_url: string, init?: RequestInit) => {
    const { query, variables } = JSON.parse(String(init?.body));
    const { where, offset } = variables;
    const parent = where.parent_table?._eq;
    let records;
    if (query === "catalog alpha") {
      const levels: Record<string, string[]> = { "": ["first", "other"], first: ["second"], second: ["third"] };
      records = (levels[parent] ?? []).map(table_name => ({ table_name, relation_type: "table" }));
    } else if (query === "catalog beta") {
      records = [];
    } else if (where.kind._eq === "table") {
      expect(where.table_name._eq).toBe("third");
      records = [{ table_name: "third", relation_type: "table", row_count: 0 }];
    } else {
      records = [{ column_name: "id", column_ordinal: 0, declared_type: "TEXT" }];
    }
    if (offset > 0) records = [];
    return { ok: true, status: 200, json: async () => ({ data: { records } }) };
  });
  vi.stubGlobal("fetch", request);
  window.history.replaceState(null, "", "/tables?foreign=keep");
  const mounted = render(<Browser providers={providers} />);
  const resourceButton = await screen.findByRole("button", { name: provider });
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(resourceButton);
  await screen.findByRole("button", { name: "first" });
  expect(screen.queryByRole("button", { name: "second" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Expand first" }));
  await screen.findByRole("button", { name: "second" });
  fireEvent.click(screen.getByRole("button", { name: "Expand second" }));
  await screen.findByRole("button", { name: "third" });
  expect(request.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))
    .filter(({ variables }) => variables.offset === 0)
    .map(({ query, variables }) => [query, variables.where.parent_table._eq]))
    .toEqual([["catalog alpha", ""], ["catalog alpha", "first"], ["catalog alpha", "second"]]);
  fireEvent.click(screen.getByRole("button", { name: "beta" }));
  await screen.findByText("No tables are published.");
  fireEvent.click(screen.getByRole("button", { name: "third" }));
  await screen.findByRole("heading", { name: "third" });
  expect(location.pathname).toBe("/tables/sources/alpha/third");
  expect(screen.queryByRole("navigation", { name: "Tables" })).toBeNull();
  const params = new URLSearchParams(location.search);
  expect(params.getAll("browseOpen")).toHaveLength(4);
  expect(params.get("foreign")).toBe("keep");
  mounted.unmount();
  render(<Browser providers={providers} />);
  await screen.findByRole("button", { name: "third" });
  fireEvent.click(screen.getByRole("button", { name: provider }));
  expect(screen.queryByRole("button", { name: "third" })).toBeNull();
  expect(new URLSearchParams(location.search).getAll("browseOpen")).toEqual([JSON.stringify(["beta"])]);
});

function openFilteredTable(options: {
  flat?: boolean;
  metadata?: unknown;
  status?: number;
  pauseFirst?: Promise<void>;
  failure?: {messages: string[]; status?: number; partial?: boolean; late?: boolean};
} = {}) {
  const {failure} = options;
  const cells = ["first", "second"].map((cell_value, index) => ({
    row_key: String(index), row_ordinal: index + 1, column_name: "tag", column_ordinal: 0,
    cell_type: "text", cell_value,
  }));
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    const {query, variables} = JSON.parse(String(init.body));
    if (query.includes("__type")) {
      requests.push("metadata");
      const other = variables.name === "Outlet__Stock__BrowseTable";
      if (!other) {
        expect(variables.name).toBe("NorthStore__Stock__BrowseTable");
        await options.pauseFirst;
      }
      const fields = [...Object.keys(cells[0]!), ...(options.flat || other ? [] : ["row_cells"])].map(name => ({name}));
      const status = options.status ?? 200;
      return {ok: status === 200, status, json: async () => options.metadata ?? {data: {__type: {fields}}}};
    }
    const {where, offset} = variables;
    const nested = query.includes("row_cells");
    const kind = where.kind._eq;
    if (kind === "cell") requests.push(nested ? "nested" : "flat");
    if (nested && failure && (!failure.late || offset > 0)) {
      const status = failure.status ?? 200;
      return {status, ok: status < 300, json: async () => ({
        data: failure.partial ? {records: []} : null, errors: failure.messages.map(message => ({message})),
      })};
    }
    const records = offset ? []
      : kind === "table" ? [{table_name: "items", relation_type: "view", row_count: 2}]
      : kind === "column" ? [{column_name: "tag", column_ordinal: 0, declared_type: "TEXT"}]
      : nested ? cells.filter(cell => cell.cell_value === where.cell_value._eq
        && cell.column_name === where.column_name._eq).map(cell => ({...cell, row_cells: [cell]}))
      : cells;
    return {ok: true, status: 200, json: async () => ({data: {records}})};
  });
  const params = new URLSearchParams({browseFilters: JSON.stringify(["tag", "second"])});
  window.history.replaceState(null, "", "/tables/sources/north_store/items?" + params);
  render(<Browser providers={providersFor(["north_store__stock__browse_table", "outlet__stock__browse_table"])}/>);
  return requests;
}

const missing = "validation failed: no such field on type NorthStore__Stock__BrowseTable: row_cells";

test("pushes a filter to any granted provider with a same-row relationship", async () => {
  const requests = openFilteredTable();
  await screen.findByText("second");
  expect(screen.queryByText("first")).toBeNull();
  expect(requests).toEqual(["metadata", "nested", "nested"]);
});

test("filters flat cells only when the granted model lacks the optional relationship", async () => {
  const requests = openFilteredTable({flat: true});
  await screen.findByText("second");
  expect(screen.queryByText("first")).toBeNull();
  expect(requests).toEqual(["metadata", "flat"]);

  const params = new URLSearchParams({browseFilters: JSON.stringify(["tag", "first"])});
  window.history.pushState(null, "", "?" + params);
  fireEvent.popState(window);
  await screen.findByText("first");
  expect(screen.queryByText("second")).toBeNull();
  expect(requests).toEqual(["metadata", "flat"]);
});

test("never switches to a flat scan after receiving a page of matches", async () => {
  const requests = openFilteredTable({failure: {messages: [missing], late: true}});
  expect((await screen.findByRole("alert")).textContent).toBe(missing);
  expect(requests).toEqual(["metadata", "nested", "nested"]);
});

test.each([
  {messages: [missing]},
  {messages: ["permission denied"]},
  {messages: [missing.replace("NorthStore", "Other")]},
  {messages: [missing, "backend unavailable"]},
  {messages: [missing], status: 403},
  {messages: [missing], status: 206},
  {messages: [missing], partial: true},
])("never retries a failed filter as an unrestricted scan (%j)", async failure => {
  const requests = openFilteredTable({failure});
  expect((await screen.findByRole("alert")).textContent).toBe(failure.messages[0]);
  expect(requests).toEqual(["metadata", "nested"]);
});

test.each([
  {metadata: {data: {__type: null}}},
  {metadata: {data: {__type: {fields: []}}}},
  {metadata: {data: {__type: {fields: [{}]}}}},
  {metadata: {data: {__type: {fields: [{name:""}]}}}},
  {metadata: {data: {__type: {fields: [{name:"row_key"}]}}}},
  {metadata: {data: {__type: {fields: [{name:"row_key"}]}}, errors: [{message: "denied"}]}},
  {status: 403},
  {status: 206},
])("never guesses relationship support after incomplete introspection (%j)", async options => {
  const requests = openFilteredTable(options);
  await screen.findByRole("alert");
  expect(requests).toEqual(["metadata"]);
});

test("a stale type lookup cannot select the reader for a different provider", async () => {
  let resume!: () => void;
  const pauseFirst = new Promise<void>(resolve => { resume = resolve; });
  const requests = openFilteredTable({pauseFirst});
  await vi.waitFor(() => expect(requests).toEqual(["metadata"]));
  window.history.pushState(null, "", "/tables/sources/outlet/items" + window.location.search);
  fireEvent.popState(window);
  await screen.findByText("second");
  await act(async () => { resume(); await pauseFirst; });
  expect(requests).toEqual(["metadata", "metadata", "flat"]);
});

test("unknown paths do not load a catalog", () => {
  window.history.replaceState(null, "", "/tables/missing/sources/alpha/third");
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(<Browser providers={providers}/>);
  expect(screen.getByRole("alert").textContent).toContain("Route not found");
  expect(fetch).not.toHaveBeenCalled();
});
