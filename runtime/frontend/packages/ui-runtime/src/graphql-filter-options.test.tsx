// @vitest-environment happy-dom

import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

function resource(): CompiledResource {
  return {
    id: "filters",
    queries: {
      tags: { id: "tags", document: "query Tags($category: String) { tags { id name description count } }" },
    },
    visualizations: {},
    interface: { root: "filter", elements: {} },
    interfaces: {
      filters: {
        root: "filter",
        elements: {
          filter: {
            type: "PageFilter",
            props: {
              control: "select",
              parameter: "tag",
              label: "Tag",
              optionSource: {
                source: "graphql",
                queryId: "tags",
                endpoint: "/graphql",
                parameterBindings: { category: "category" },
                resultPath: ["data", "tags"],
                valueField: "id",
                labelField: "name",
                descriptionField: "description",
                countField: "count",
              },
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
          tag: { type: "string", allowEmpty: false },
          category: { type: "string", allowEmpty: false, default: "all" },
          view: { type: "enum", values: ["list", "grid"], default: "list" },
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

test("loads finite GraphQL options and exposes mapped labels, counts, and descriptions", async () => {
  let resolveResponse!: (value: Response) => void;
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => {
    resolveResponse = resolve;
  })));
  window.history.replaceState(null, "", "/filters?tag=beta");
  render(<ResourceRenderer resource={resource()} />);

  expect(screen.getByText("Loading options…")).toBeTruthy();
  expect((screen.getByLabelText("Tag") as HTMLSelectElement).value).toBe("beta");

  resolveResponse({
    ok: true,
    json: () => Promise.resolve({ data: { tags: [
      { id: "alpha", name: "Alpha", description: "First tag", count: 2 },
      { id: "beta", name: "Beta", description: "Second tag", count: 5 },
    ] } }),
  } as Response);

  await waitFor(() => expect(screen.queryByText("Loading options…")).toBeNull());
  const selected = screen.getByRole("option", { name: "Beta (5)" });
  expect((selected as HTMLOptionElement).selected).toBe(true);
  expect(selected.getAttribute("title")).toBe("Second tag");
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0]?.[1]?.body)).variables).toEqual({ category: "all" });
});

test("preserves a URL selection missing from the loaded options", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ data: { tags: [{ id: "alpha", name: "Alpha" }] } }),
  } as Response)));
  window.history.replaceState(null, "", "/filters?tag=missing");
  render(<ResourceRenderer resource={resource()} />);

  const orphan = await screen.findByRole("option", { name: "missing (unavailable)" });
  expect((orphan as HTMLOptionElement).selected).toBe(true);
  expect(new URLSearchParams(window.location.search).get("tag")).toBe("missing");
});

test("renders GraphQL and malformed-option errors without clearing the URL selection", async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({ errors: [{ message: "Options unavailable" }] }),
    } as Response)
    .mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({ data: { tags: [{ id: "alpha" }] } }),
    } as Response);
  vi.stubGlobal("fetch", fetchMock);
  window.history.replaceState(null, "", "/filters?tag=missing");
  const view = render(<ResourceRenderer resource={resource()} />);

  expect((await screen.findByRole("alert")).textContent).toContain("Options unavailable");
  expect((screen.getByLabelText("Tag") as HTMLSelectElement).value).toBe("missing");

  view.unmount();
  render(<ResourceRenderer resource={resource()} />);
  expect((await screen.findByRole("alert")).textContent).toContain("labelField");
  expect(new URLSearchParams(window.location.search).get("tag")).toBe("missing");
});

test("refetches only when resolved option-source variables change", async () => {
  const fetchMock = vi.fn((request: RequestInfo | URL, init?: RequestInit) => {
    const variables = JSON.parse(String(init?.body)).variables;
    return Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ data: { tags: [{ id: variables.category, name: variables.category }] } }),
    } as Response);
  });
  vi.stubGlobal("fetch", fetchMock);
  window.history.replaceState(null, "", "/filters?category=backend&view=list");
  render(<ResourceRenderer resource={resource()} />);
  expect(await screen.findByRole("option", { name: "backend" })).toBeTruthy();

  window.history.pushState(null, "", "/filters?category=backend&view=grid");
  fireEvent.popState(window);
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

  window.history.pushState(null, "", "/filters?category=frontend&view=grid");
  fireEvent.popState(window);
  expect(await screen.findByRole("option", { name: "frontend" })).toBeTruthy();
  expect(fetchMock).toHaveBeenCalledTimes(2);
});

test("ignores an older option response after bound parameters change", async () => {
  const responses: Array<(value: Response) => void> = [];
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => responses.push(resolve))));
  window.history.replaceState(null, "", "/filters?category=old");
  render(<ResourceRenderer resource={resource()} />);
  await waitFor(() => expect(responses).toHaveLength(1));

  window.history.pushState(null, "", "/filters?category=new");
  fireEvent.popState(window);
  await waitFor(() => expect(responses).toHaveLength(2));

  responses[1]!({
    ok: true,
    json: () => Promise.resolve({ data: { tags: [{ id: "new", name: "New" }] } }),
  } as Response);
  expect(await screen.findByRole("option", { name: "New" })).toBeTruthy();

  responses[0]!({
    ok: true,
    json: () => Promise.resolve({ data: { tags: [{ id: "stale", name: "Stale" }] } }),
  } as Response);
  await waitFor(() => expect(screen.queryByRole("option", { name: "Stale" })).toBeNull());
  expect(screen.getByRole("option", { name: "New" })).toBeTruthy();
});
