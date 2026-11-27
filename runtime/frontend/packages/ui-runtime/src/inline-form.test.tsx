// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("inline form exposes draft values for literal preview and submits through Form API", async () => {
  const fetcher = vi.fn(async (url: unknown, _options?: RequestInit) => ({ ok: true, json: async () => url === "/graphql" ? { data: { rows: [{ name: "SHOP_% A" }, { name: "SHOP_OTHER" }] } } : { uuid: "saved" } }));
  vi.stubGlobal("fetch", fetcher);
  const field = (name: string) => ({ $context: ["form", "values", name] });
  const resource = { id: "test", queries: { rows: { id: "rows", document: "query Rows { rows { name } }" } }, interface: { root: "query", elements: {
    query: { type: "Query", props: { queryId: "rows", endpoint: "/graphql", resultSelector: ["data", "rows"], as: "rows" }, children: ["editor"] },
    editor: { type: "Details", props: { label: "Edit merchant" }, children: ["form"] },
    form: { type: "Form", props: { ariaLabel: "Rule", endpoint: "/api/forms", onSuccess: { type: "refreshQueries", queryIds: ["rows"] }, initialValues: { pattern: "SHOP_%", match_type: "prefix" } }, children: ["pattern", "kind", "preview", "submit"] },
    pattern: { type: "TextInput", props: { name: "pattern", label: "Pattern", defaultValue: field("pattern") }, children: [] },
    kind: { type: "SelectInput", props: { name: "match_type", label: "Match", defaultValue: field("match_type"), options: [{ value: "exact", label: "Exact" }, { value: "prefix", label: "Prefix" }] }, children: [] },
    preview: { type: "MatchPreview", props: { items: { $context: ["rows"] }, field: "name", pattern: field("pattern"), matchType: field("match_type") }, children: [] },
    submit: { type: "SubmitButton", props: { label: "Save" }, children: [] },
  } } } as unknown as CompiledResource;
  render(<ResourceRenderer resource={resource} />);
  expect(await screen.findByText("Matched transactions: 1")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Pattern"), { target: { value: "SHOP_" } });
  expect(screen.getByText("Matched transactions: 2")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Match"), { target: { value: "exact" } });
  expect(screen.getByText("Matched transactions: 0")).toBeTruthy();
  fireEvent.submit(screen.getByRole("form", { name: "Rule" }));
  await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url === "/graphql")).toHaveLength(2));
  const submission = fetcher.mock.calls.find(([url]) => url === "/api/forms")!;
  expect(JSON.parse(String(submission[1]!.body))).toEqual({ pattern: "SHOP_", match_type: "exact" });
});

test("select renders tag choices from a GraphQL result", async () => {
  const fetcher = vi.fn(async (url: unknown, _options?: RequestInit) => ({
    ok: true,
    json: async () => url === "/graphql"
      ? { data: { tags: [{ value: "omv", label: "OMV" }, { value: "fuel", label: "Fuel" }] } }
      : {},
  }));
  vi.stubGlobal("fetch", fetcher);
  const resource = { id: "test", queries: { tags: { id: "tags", document: "query Tags { tags { value label } }" } }, interface: {
    root: "query", elements: {
      query: { type: "Query", props: { queryId: "tags", endpoint: "/graphql", resultSelector: ["data", "tags"], as: "tags" }, children: ["form"] },
      form: { type: "Form", props: { ariaLabel: "Link", endpoint: "/api/forms" }, children: ["tag", "submit"] },
      tag: { type: "SelectInput", props: { name: "tag_id", label: "Tag", optionsFrom: { $context: ["tags"] } }, children: [] },
      submit: { type: "SubmitButton", props: { label: "Save" }, children: [] },
    },
  } } as unknown as CompiledResource;
  render(<ResourceRenderer resource={resource} />);
  expect(await screen.findByRole("option", { name: "Fuel" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Tag"), { target: { value: "fuel" } });
  fireEvent.submit(screen.getByRole("form", { name: "Link" }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith("/api/forms", expect.objectContaining({ body: '{"tag_id":"fuel"}' })));
});
