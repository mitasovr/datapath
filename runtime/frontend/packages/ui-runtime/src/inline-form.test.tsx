// @vitest-environment happy-dom
import React from "react";
import { readFileSync } from "node:fs";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("inline form exposes draft values for literal preview and submits through Form API", async () => {
  const fetcher = vi.fn(async (url: unknown, _options?: RequestInit) => ({ ok: true, json: async () => url === "/graphql" ? { data: { rows: [{ name: "SHOP_% A" }, { name: "SHOP_OTHER" }] } } : { uuid: "saved" } }));
  vi.stubGlobal("fetch", fetcher);
  const field = (name: string) => ({ $context: ["form", "values", name] });
  const resource = { id: "test", queries: { rows: { id: "rows", document: "query Rows { rows { name } }" } }, visualizations: {}, interface: { root: "query", elements: {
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
  const resource = { id: "test", queries: { tags: { id: "tags", document: "query Tags { tags { value label } }" } }, visualizations: {}, interface: {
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

test("banking tag groups add and remove links through the journal", async () => {
  const resourcePath = "../../examples/ui-vega/.datapath/resources/banking";
  const read = (path: string) => readFileSync(`${resourcePath}/${path}`, "utf8");
  const fuel = "00000000-0000-4000-8000-000000000001";
  const travel = "00000000-0000-4000-8000-000000000002";
  const merchant = "00000000-0000-4000-8000-000000000003";
  const tags = [{ value: fuel, label: "Fuel" }, { value: travel, label: "Travel" }, { value: merchant, label: "OMV" }];
  const groups = tags.slice(0, 2);
  let links: Record<string, string>[] = [];
  const fetcher = vi.fn(async (url: unknown, options?: RequestInit) => {
    if (url === "/graphql") return { ok: true, json: async () => ({ data: { tags, groups, links } }) };
    const event = JSON.parse(String(options?.body));
    if (Array.isArray(event)) {
      const name = event.find((item) => item.field === "name");
      const option = { value: name.tag_id, label: name.value };
      tags.push(option);
      groups.push(option);
      return { ok: true, json: async () => event };
    }
    if (event.child_tag_id === event.parent_tag_id) {
      return { ok: false, status: 422, json: async () => ({ error: "Tag link creates a cycle" }) };
    }
    links = event.deleted === "1" ? [] : [{ ...event, child_name: "OMV", parent_name: "Fuel" }];
    return { ok: true, json: async () => event };
  });
  vi.stubGlobal("fetch", fetcher);
  const resource = { id: "banking", queries: { tag_links: { id: "tag_links", document: read("graphql/tag-links.graphql") } }, visualizations: {}, interface: JSON.parse(read("ui/tag-links.json")) } as unknown as CompiledResource;
  render(<ResourceRenderer resource={resource} />);
  const child = await screen.findByLabelText("Child tag");
  const parent = screen.getByLabelText("Parent group") as HTMLSelectElement;
  expect([...parent.options].map((option) => option.value)).toEqual(["", fuel, travel]);
  fireEvent.change(child, { target: { value: merchant } });
  fireEvent.change(parent, { target: { value: fuel } });
  fireEvent.submit(screen.getByRole("form", { name: "Add link" }));
  const remove = await screen.findByRole("form", { name: "Remove link" });
  expect(links[0]).toMatchObject({ child_tag_id: merchant, parent_tag_id: fuel, deleted: "0", type: "bank_tag_link_event" });
  fireEvent.change(child, { target: { value: fuel } });
  fireEvent.change(parent, { target: { value: fuel } });
  fireEvent.submit(screen.getByRole("form", { name: "Add link" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Tag link creates a cycle");
  expect(screen.getByRole("form", { name: "Remove link" })).toBeTruthy();
  fireEvent.submit(remove);
  await waitFor(() => expect(screen.queryByRole("form", { name: "Remove link" })).toBeNull());
  (screen.getByText("Create a group").closest("details") as HTMLDetailsElement).open = true;
  const groupForm = screen.getByRole("form", { name: "Create a group" });
  fireEvent.change(within(groupForm).getByLabelText("Group name"), { target: { value: "Trips" } });
  fireEvent.submit(groupForm);
  await waitFor(() => expect(within(parent).getByRole("option", { name: "Trips" })).toBeTruthy());
});

test("banking transaction row shows conflicting rules and creates a tag and rule in one request", async () => {
  const path = "../../examples/ui-vega/.datapath/resources/banking";
  const merchant = "00000000-0000-4000-8000-000000000001";
  const other = "00000000-0000-4000-8000-000000000002";
  const matches = [
    { tag_id: merchant, name: "OMV", pattern: "OMV%", provider_id: "bank", rule_id: "rule-a", revision: "rev-a" },
    { tag_id: other, name: "Other", pattern: "OMV SHOP", provider_id: "bank", rule_id: "rule-b", revision: "rev-b" },
  ];
  const rows = [{
    occurred_at: "2026-01-01", value: -5, currency: "EUR", description: null, source_unique_key: null,
    transaction_type: null, source_files: null, unique_key: "shop", provider_id: "bank", subject_id: "owner", merchant_original: "OMV SHOP",
    merchant: null, merchant_rule_status: "conflict", merchant_rule_pattern: "%OMV%", merchant_rule_replacement: "OMV",
    rule_matches: matches, group_tag_ids: [],
  }];
  const tags = [{ value: merchant, label: "OMV" }, { value: other, label: "Other" }];
  const fetcher = vi.fn(async (url: unknown, options?: RequestInit) => {
    const request = JSON.parse(String(options?.body));
    if (url === "/graphql") {
      const data = request.query.includes("BankingTagChoices")
        ? { banking__sources__tags_current: tags }
        : { banking__sources__transactions: rows };
      return { ok: true, json: async () => ({ data }) };
    }
    return { ok: true, json: async () => request };
  });
  vi.stubGlobal("fetch", fetcher);
  const resource = {
    id: "banking",
    queries: {
      tag_choices: { id: "tag_choices", document: readFileSync(`${path}/graphql/tag-choices.graphql`, "utf8") },
      transactions: { id: "transactions", document: readFileSync(`${path}/graphql/transactions.graphql`, "utf8") },
    },
    visualizations: {},
    interface: { root: "unused", elements: {} },
    interfaces: { transactions: JSON.parse(readFileSync(`${path}/ui/transactions.json`, "utf8")) },
    routes: { version: 1, root: { id: "home", interface: "transactions", search: {
      sort: { type: "enum", values: ["occurred_at"], default: "occurred_at" },
      direction: { type: "enum", values: ["asc", "desc"], default: "desc" },
    } } },
  } as unknown as CompiledResource;
  render(<ResourceRenderer resource={resource} />);
  expect(await screen.findByText("Merchant conflict")).toBeTruthy();
  const row = screen.getByText("Merchant conflict").closest("tr")!;
  for (const details of row.querySelectorAll("details")) details.open = true;
  expect(screen.getByText("OMV SHOP")).toBeTruthy();
  const form = screen.getByRole("form", { name: "Create tag and assign rule" });
  fireEvent.change(within(form).getByLabelText("Tag name"), { target: { value: "Road supplies" } });
  fireEvent.change(within(form).getByLabelText("Tag kind"), { target: { value: "group" } });
  fireEvent.submit(form);
  const getSubmission = () => fetcher.mock.calls.find(([url]) => url === "/api/forms");
  await waitFor(() => expect(getSubmission()).toBeTruthy());
  const batch = JSON.parse(String(getSubmission()![1]!.body));
  expect(batch).toEqual([
    { type: "bank_tag_event", tag_id: batch[0].tag_id, field: "name", value: "Road supplies" },
    { type: "bank_tag_event", tag_id: batch[0].tag_id, field: "tag_kind", value: "group" },
    { type: "bank_tag_rule_event", tag_id: batch[0].tag_id, rule_id: expect.any(String), provider_id: "bank", pattern: "%OMV%", deleted: "0" },
  ]);
});
