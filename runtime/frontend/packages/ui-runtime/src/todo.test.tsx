// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { ResourceRenderer } from "./index.js";
import type { CompiledResource } from "@datapath/contracts";

const resource: CompiledResource = {
  id: "todos",
  queries: {
    todo_list: { id: "todo_list", document: "query TodoList { todo_list { uuid title done deleted } }" },
  },
  visualizations: {},
  interface: {
    root: "todos",
    elements: {
      todos: {
        type: "TodoList",
        props: {
          source: "graphql",
          queryId: "todo_list",
          endpoint: "/graphql",
          mutationEndpoint: "/api/forms",
          resultPath: ["data", "todo_list"],
        },
        children: ["summary", "items"],
      },
      summary: { type: "TodoSummary", props: {}, children: [] },
      items: { type: "TodoItems", props: { emptyMessage: "Empty" }, children: [] },
    },
  },
};

function jsonResponse(value: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(value),
  } as Response);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TodoList", () => {
  test("persists toggle and rename actions and reloads rows after each mutation", async () => {
    const todo = { uuid: "task-1", title: "First title", done: 0, deleted: 0 };
    const actions: Array<Record<string, unknown>> = [];
    let graphqlRequests = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      if (String(input) === "/graphql") {
        graphqlRequests += 1;
        return jsonResponse({ data: { todo_list: [{ ...todo }] } });
      }
      const action = JSON.parse(String(init?.body)) as Record<string, unknown>;
      actions.push(action);
      if (action.field === "done") todo.done = action.value === "1" ? 1 : 0;
      if (action.field === "title") todo.title = String(action.value);
      return jsonResponse({ uuid: "event-1", ...action });
    }));

    render(<ResourceRenderer resource={resource} />);
    const checkbox = await screen.findByRole("checkbox", { name: "First title" });
    fireEvent.click(checkbox);
    await waitFor(() => expect((screen.getByRole("checkbox", { name: "First title" }) as HTMLInputElement).checked).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Rename First title" }), {
      target: { value: "Renamed title" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Renamed title");

    expect(actions).toEqual([
      { type: "todo_action", task_uuid: "task-1", field: "done", value: "1" },
      { type: "todo_action", task_uuid: "task-1", field: "title", value: "Renamed title" },
    ]);
    expect(graphqlRequests).toBe(3);
  });

  test("shows a mutation error and keeps the server-backed state", async () => {
    vi.stubGlobal("fetch", vi.fn((input: string | URL | Request) => (
      String(input) === "/graphql"
        ? jsonResponse({ data: { todo_list: [{ uuid: "task-1", title: "Task", done: 0, deleted: 0 }] } })
        : jsonResponse({ error: "Storage unavailable" }, 500)
    )));

    render(<ResourceRenderer resource={resource} />);
    const checkbox = await screen.findByRole("checkbox", { name: "Task" });
    fireEvent.click(checkbox);

    expect((await screen.findByRole("alert")).textContent).toContain("Storage unavailable");
    expect((screen.getByRole("checkbox", { name: "Task" }) as HTMLInputElement).checked).toBe(false);
  });
});
