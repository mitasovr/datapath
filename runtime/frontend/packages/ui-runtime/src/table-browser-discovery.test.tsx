// @vitest-environment happy-dom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const discovery = vi.hoisted(() => ({
  discoverBrowserProviders: vi.fn(),
  providers: [
    { id: "alpha", scope: "a", field: "alpha__physical", document: "query { records: alpha__physical { kind } }" },
    { id: "beta", scope: "b", field: "beta__physical", document: "query { records: beta__physical { kind } }" },
  ],
}));
vi.mock("./browser-discovery.js", () => ({
  discoverBrowserProviders: discovery.discoverBrowserProviders,
  selectBrowserProvider: (providers: typeof discovery.providers, id?: string) =>
    providers.find(provider => provider.id === id || provider.scope === id) ?? (id === undefined && providers.length === 1 ? providers[0] : undefined),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  discovery.discoverBrowserProviders.mockReset();
  window.history.replaceState(null, "", "/");
});

function resource(query: Record<string, unknown>, browser = false): CompiledResource {
  return {
    id: "browser",
    queries: {},
    interfaces: {
      home: { root: "discover", elements: {
        discover: { type: "TableBrowserQuery", props: { mode: "discover", as: "resources" }, children: ["name", "outlet"] },
        name: { type: "Text", props: { value: { $context: ["resources", "0", "id"] } }, children: [] },
        outlet: { type: "Outlet", props: {}, children: [] },
      } },
      browse: { root: "query", elements: {
        query: { type: "TableBrowserQuery", props: { mode: "query", resource: { $context: ["parameters", "resource"] }, ...query }, children: ["result"] },
        result: browser
          ? { type: "TableBrowser", props: {}, children: [] }
          : { type: "Text", props: { value: { $context: ["records", "0", "kind"] } }, children: [] },
      } },
    },
    routes: { version: 1, root: { id: "home", interface: "home", children: [
      { id: "browse", path: ":resource/:table", interface: "browse" },
    ] } },
  } as CompiledResource;
}

function navigate(path: string) {
  window.history.pushState(null, "", path);
  fireEvent.popState(window);
}

test("shares discovery across routes and scopes records to the current resource and table", async () => {
  discovery.discoverBrowserProviders.mockResolvedValue(discovery.providers);
  const responses: ((value: unknown) => void)[] = [];
  const fetchMock = vi.fn((_url: string, _init?: RequestInit) => new Promise(resolve => responses.push(resolve)));
  vi.stubGlobal("fetch", fetchMock);
  navigate("/alpha/first");
  render(<ResourceRenderer resource={resource({
    as: "records", table: { $context: ["parameters", "table"] }, variables: { limit: 5, where: { kind: { _eq: "column" } } },
  })} />);

  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  expect(screen.getByText("alpha")).toBeTruthy();
  const first = fetchMock.mock.calls[0][1]!;
  expect(JSON.parse(String(first.body))).toEqual({
    query: discovery.providers[0].document, variables: {
      limit: 5, where: { kind: { _eq: "column" }, table_name: { _eq: "first" } },
    },
  });
  navigate("/beta/second");
  expect(first.signal?.aborted).toBe(true);
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  expect(discovery.discoverBrowserProviders).toHaveBeenCalledTimes(1);
  expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body)).query).toBe(discovery.providers[1].document);

  responses[1]({ ok: true, json: async () => ({ data: { records: [{ kind: "current" }] } }) });
  await screen.findByText("current");
  responses[0]({ ok: true, json: async () => ({ data: { records: [{ kind: "stale" }] } }) });
  await waitFor(() => expect(screen.queryByText("stale")).toBeNull());
});

test("supports a dynamic table browser and preserves its provider on table navigation", async () => {
  discovery.discoverBrowserProviders.mockResolvedValue(discovery.providers);
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    const { query, variables } = JSON.parse(String(init?.body));
    expect(query).toBe(discovery.providers[1].document);
    const kind = variables?.where?.kind?._eq;
    const records = variables.offset > 0 ? [] : kind === "table"
      ? ["first", "second"].map(table_name => ({ table_name, relation_type: "table", row_count: 0 }))
      : [{ column_name: "id", column_ordinal: 0, declared_type: "TEXT" }];
    return { ok: true, json: async () => ({ data: { records } }) };
  });
  vi.stubGlobal("fetch", fetchMock);
  navigate("/beta/first");
  render(<ResourceRenderer resource={resource({}, true)} />);
  await screen.findByText("No rows match the selected options.");
  fireEvent.click(screen.getByRole("button", { name: "second TABLE" }));
  expect(location.pathname).toBe("/beta/second");
  await screen.findByText("No rows match the selected options.");
  expect(discovery.discoverBrowserProviders).toHaveBeenCalledTimes(1);
  expect(fetchMock.mock.calls.map(([, init]) => JSON.parse(String(init?.body))).every(request => request.variables?.where)).toBe(true);
});

test("reports an unavailable provider without querying another provider", async () => {
  discovery.discoverBrowserProviders.mockResolvedValue(discovery.providers);
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  navigate("/missing/first");
  render(<ResourceRenderer resource={resource({ as: "records" })} />);
  expect((await screen.findByRole("alert")).textContent).toContain("missing");
  expect(fetchMock).not.toHaveBeenCalled();
});

test("keeps the discovery layout available when there are no providers", async () => {
  discovery.discoverBrowserProviders.mockResolvedValue([]);
  const compiled = resource({});
  compiled.interfaces!.home!.elements.name!.props.value = "Catalog";
  render(<ResourceRenderer resource={compiled} />);
  expect(await screen.findByText("No tables are published.")).toBeTruthy();
  expect(screen.getByText("Catalog")).toBeTruthy();
});

test("displays a scoped GraphQL error and never renders stale rows", async () => {
  discovery.discoverBrowserProviders.mockResolvedValue(discovery.providers);
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    const { query } = JSON.parse(String(init?.body));
    return {
      ok: true, json: async () => query === discovery.providers[0].document
        ? { data: { records: [{ kind: "previous result" }] } }
        : { errors: [{ message: "provider read failed" }] },
    };
  }));
  navigate("/alpha/first");
  render(<ResourceRenderer resource={resource({ as: "records" })} />);
  await screen.findByText("previous result");
  navigate("/beta/second");
  expect(screen.queryByText("previous result")).toBeNull();
  expect((await screen.findByRole("alert")).textContent).toBe("provider read failed");
});

test("loads one catalog level at a time and restores expanded branches from the URL", async () => {
  const compiled = resource({}, true);
  const read = (file: string) => JSON.parse(readFileSync(resolve(
    "../../examples/ui-vega/.datapath/resources/table_browser", file), "utf8"));
  compiled.interfaces!.home = read("ui/home.json");
  compiled.interface = compiled.interfaces!.home;
  compiled.routes = read("routes.json");
  compiled.interfaces!.browse = read("ui/browse.json");
  discovery.discoverBrowserProviders.mockResolvedValue(discovery.providers.map(item => ({
    ...item, catalogDocument: `catalog ${item.id}`, catalogHasParent: true,
  })));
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
    return { ok: true, json: async () => ({ data: { records } }) };
  });
  vi.stubGlobal("fetch", request);
  window.history.replaceState(null, "", "/?foreign=keep");
  const mounted = render(<ResourceRenderer resource={compiled} />);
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
  expect(location.pathname).toBe("/sources/alpha/third");
  expect(screen.queryByRole("navigation", { name: "Tables" })).toBeNull();
  const params = new URLSearchParams(location.search);
  expect(params.getAll("browseOpen")).toHaveLength(4);
  expect(params.get("foreign")).toBe("keep");
  mounted.unmount();
  render(<ResourceRenderer resource={compiled} />);
  await screen.findByRole("button", { name: "third" });
  fireEvent.click(screen.getByRole("button", { name: provider }));
  expect(screen.queryByRole("button", { name: "third" })).toBeNull();
  expect(new URLSearchParams(location.search).getAll("browseOpen")).toEqual([JSON.stringify(["beta"])]);
});
