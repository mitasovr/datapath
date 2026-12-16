// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Browser } from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/browser";

afterEach(() => {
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
    return { ok: true, json: async () => ({ data: { records } }) };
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
