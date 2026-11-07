// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

test("composes headers and cells, drives query and aria-sort from URL actions and restores history", async () => {
  const request = vi.fn(async (_url: unknown, _options?: RequestInit) => ({ ok: true, json: async () => ({ data: { rows: [{ title: "Example" }] } }) }));
  vi.stubGlobal("fetch", request);
  const asc = { $eq: [{ $context: ["search", "direction"] }, "asc"] };
  const resource = {
    id: "table", queries: { rows: { id: "rows", document: "query Rows($direction: String) { rows { title } }" } }, visualizations: {},
    routes: { version: 1, root: { id: "home", interface: "main", search: { direction: { type: "enum", values: ["asc", "desc"], default: "asc" } } } },
    interface: { root: "query", elements: {} },
    interfaces: { main: { root: "query", elements: {
      query: { type: "Query", props: { queryId: "rows", endpoint: "/graphql", resultSelector: ["data", "rows"], as: "rows", parameterBindings: { direction: "direction" } }, children: ["table"] },
      table: { type: "Table", props: {}, children: ["head", "body"] },
      head: { type: "TableHead", props: {}, children: ["headerRow"] },
      headerRow: { type: "TableRow", props: {}, children: ["header"] },
      header: { type: "TableHeader", props: { sort: { $if: [asc, "ascending", "descending"] } }, children: ["button"] },
      button: { type: "ActionButton", props: { label: "Title", action: { type: "updateSearch", set: { direction: { $if: [asc, "desc", "asc"] } } } }, children: [] },
      body: { type: "TableBody", props: {}, children: ["rows"] },
      rows: { type: "ForEach", props: { items: { $context: ["rows"] }, as: "row" }, children: ["row"] },
      row: { type: "TableRow", props: {}, children: ["cell"] },
      cell: { type: "TableCell", props: { value: { $context: ["row", "title"] } }, children: [] },
    } } },
  } as unknown as CompiledResource;
  window.history.replaceState(null, "", "/?direction=asc&keep=yes");
  render(<ResourceRenderer resource={resource} />);
  await screen.findByRole("cell", { name: "Example" });
  expect(screen.getByRole("columnheader").getAttribute("aria-sort")).toBe("ascending");
  fireEvent.click(screen.getByRole("button", { name: "Title" }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("direction")).toBe("desc"));
  await waitFor(() => expect(screen.getByRole("columnheader").getAttribute("aria-sort")).toBe("descending"));
  expect(window.location.search).toContain("keep=yes");
  await waitFor(() => expect(JSON.parse(String(request.mock.calls.at(-1)![1]!.body)).variables.direction).toBe("desc"));
  window.history.back();
  await waitFor(() => expect(screen.getByRole("columnheader").getAttribute("aria-sort")).toBe("ascending"));
  window.history.forward();
  await waitFor(() => expect(screen.getByRole("columnheader").getAttribute("aria-sort")).toBe("descending"));
  cleanup();
  render(<ResourceRenderer resource={resource} />);
  await screen.findByRole("cell", { name: "Example" });
  expect(screen.getByRole("columnheader").getAttribute("aria-sort")).toBe("descending");
});
