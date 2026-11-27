// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const resource: CompiledResource = {
  id: "banking",
  queries: {},

  interface: {
    root: "form",
    elements: {
      form: {
        type: "Form",
        props: { ariaLabel: "Import statement", endpoint: "/api/forms" },
        children: ["type", "file", "submit"],
      },
      type: {
        type: "HiddenInput",
        props: { name: "type", value: "bank_statement_import" },
        children: [],
      },
      file: {
        type: "FileInput",
        props: { name: "tables", label: "Statement", accept: ".xlsx", required: true },
        children: [],
      },
      submit: { type: "SubmitButton", props: { label: "Import" }, children: [] },
    },
  },
};

const uuidResource: CompiledResource = {
  id: "uuid-form",
  queries: {},

  interface: {
    root: "form",
    elements: {
      form: {
        type: "Form",
        props: { ariaLabel: "Create records", endpoint: "/api/forms" },
        children: ["type", "first", "same", "other", "submit"],
      },
      type: {
        type: "HiddenInput",
        props: { name: "type", value: "record_field_event" },
        children: [],
      },
      first: {
        type: "UUIDInput",
        props: { name: "first_uuid", seed: "row1" },
        children: [],
      },
      same: {
        type: "UUIDInput",
        props: { name: "same_uuid", seed: "row1" },
        children: [],
      },
      other: {
        type: "UUIDInput",
        props: { name: "other_uuid", seed: "row2" },
        children: [],
      },
      submit: { type: "SubmitButton", props: { label: "Create" }, children: [] },
    },
  },
};

const groupedResource: CompiledResource = {
  id: "grouped-form",
  queries: {},

  interface: {
    root: "form",
    elements: {
      form: {
        type: "Form",
        props: { ariaLabel: "Create fields", endpoint: "/api/forms" },
        children: ["type", "container", "product", "price", "submit"],
      },
      type: { type: "HiddenInput", props: { name: "type", value: "record_field_event" }, children: [] },
      container: { type: "UUIDInput", props: { name: "container_uuid", seed: "form" }, children: [] },
      product: { type: "FieldGroup", props: {}, children: ["productRecord", "productField", "productValue"] },
      productRecord: { type: "UUIDInput", props: { name: "record_uuid", seed: "row1" }, children: [] },
      productField: { type: "HiddenInput", props: { name: "field", value: "product" }, children: [] },
      productValue: { type: "HiddenInput", props: { name: "value", value: "MVP1" }, children: [] },
      price: { type: "FieldGroup", props: {}, children: ["priceRecord", "priceField", "priceValue"] },
      priceRecord: { type: "UUIDInput", props: { name: "record_uuid", seed: "row1" }, children: [] },
      priceField: { type: "HiddenInput", props: { name: "field", value: "price" }, children: [] },
      priceValue: { type: "HiddenInput", props: { name: "value", value: "10.00" }, children: [] },
      submit: { type: "SubmitButton", props: { label: "Create" }, children: [] },
    },
  },
};

const editResource: CompiledResource = {
  id: "todos",
  queries: {
    todo_by_id: {
      id: "todo_by_id",
      document: "query TodoById($todoId: String!) { todo(uuid: $todoId) { uuid title } }",
    },
  },

  interface: { root: "empty", elements: { empty: { type: "EmptyState", props: { message: "Empty" }, children: [] } } },
  interfaces: {
    details: {
      root: "outlet",
      elements: {
        outlet: { type: "Outlet", props: {}, children: [] },
      },
    },
    edit: {
      root: "query",
      elements: {
        query: {
          type: "Query",
          props: {
            queryId: "todo_by_id",
            endpoint: "/graphql",
            variables: { todoId: { $context: ["parameters", "todoId"] } },
            resultSelector: ["data", "todo"],
            as: "todo",
          },
          children: ["form"],
        },
        form: {
          type: "Form",
          props: {
            ariaLabel: "Edit todo",
            endpoint: "/api/forms",
            onSuccess: {
              type: "navigate",
              to: {
                route: "todoDetails",
                params: { todoId: { $context: ["todo", "uuid"] } },
              },
            },
          },
          children: ["type", "taskUuid", "field", "title", "submit"],
        },
        type: { type: "HiddenInput", props: { name: "type", value: "todo_action" }, children: [] },
        taskUuid: { type: "HiddenInput", props: { name: "task_uuid", value: { $context: ["todo", "uuid"] } }, children: [] },
        field: { type: "HiddenInput", props: { name: "field", value: "title" }, children: [] },
        title: { type: "TextInput", props: { name: "value", label: "Title", defaultValue: { $context: ["todo", "title"] } }, children: [] },
        submit: { type: "SubmitButton", props: { label: "Save" }, children: [] },
      },
    },
  },
  routes: {
    version: 1,
    root: {
      id: "todoDetails",
      path: "todos/:todoId",
      interface: "details",
      children: [{ id: "editTodo", path: "edit", interface: "edit" }],
    },
  },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Form", () => {
  test.each(["single", "multiple"])("runs onSuccess after an edit accepted by %s destination(s)", async (destinations) => {
    const requests: Array<{ url: string; body: unknown }> = [];
    vi.stubGlobal("fetch", vi.fn((input: string | URL | Request, init?: RequestInit) => {
      const url = String(input);
      const body = JSON.parse(String(init?.body)) as unknown;
      requests.push({ url, body });
      if (url === "/graphql") {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ data: { todo: { uuid: "task-1", title: "Buy milk" } } }),
        } as Response);
      }
      const response = destinations === "multiple"
        ? ["todos", "archive"].map(resourceId => ({ resourceId, entity: body }))
        : body;
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(response) } as Response);
    }));
    window.history.replaceState(null, "", "/todos/task-1/edit");

    const { container } = render(<ResourceRenderer resource={editResource} />);
    const title = await screen.findByLabelText("Title") as HTMLInputElement;
    expect(title.value).toBe("Buy milk");
    expect(container.querySelector<HTMLInputElement>('input[name="task_uuid"]')?.value).toBe("task-1");

    fireEvent.change(title, { target: { value: "Buy oat milk" } });
    fireEvent.submit(screen.getByRole("form", { name: "Edit todo" }));

    await waitFor(() => expect(requests).toHaveLength(2));
    expect(requests[1]).toEqual({
      url: "/api/forms",
      body: { type: "todo_action", task_uuid: "task-1", field: "title", value: "Buy oat milk" },
    });
    await waitFor(() => expect(window.location.pathname).toBe("/todos/task-1"));
  });

  test("submits FieldGroup children as complete entities in declaration order", async () => {
    const requests: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn((_input: string | URL | Request, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as unknown;
      requests.push(body);
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) } as Response);
    }));

    render(<ResourceRenderer resource={groupedResource} />);
    fireEvent.submit(screen.getByRole("form", { name: "Create fields" }));

    await waitFor(() => expect(requests).toHaveLength(1));
    const payload = requests[0] as Record<string, string>[];
    expect(payload).toHaveLength(2);
    expect(payload.map((entity) => entity.field)).toEqual(["product", "price"]);
    expect(payload.map((entity) => entity.value)).toEqual(["MVP1", "10.00"]);
    expect(payload[0]!.type).toBe("record_field_event");
    expect(payload[0]!.container_uuid).toBe(payload[1]!.container_uuid);
    expect(payload[0]!.record_uuid).toBe(payload[1]!.record_uuid);
  });

  test("reports a common and grouped field name collision without submitting", async () => {
    const conflictingResource = structuredClone(groupedResource);
    conflictingResource.interface.elements.productRecord = {
      type: "UUIDInput",
      props: { name: "container_uuid", seed: "row1" },
      children: [],
    };
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);

    render(<ResourceRenderer resource={conflictingResource} />);
    fireEvent.submit(screen.getByRole("form", { name: "Create fields" }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      'FieldGroup field "container_uuid" conflicts with a common form field',
    );
    expect(fetch).not.toHaveBeenCalled();
  });

  test("derives stable UUIDs from the form namespace and rotates them after success", async () => {
    const requests: Record<string, unknown>[] = [];
    vi.stubGlobal("fetch", vi.fn((_input: string | URL | Request, init?: RequestInit) => {
      requests.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve(requests.at(-1)),
      } as Response);
    }));

    const { container } = render(<ResourceRenderer resource={uuidResource} />);
    const first = container.querySelector<HTMLInputElement>('input[name="first_uuid"]')!;
    const same = container.querySelector<HTMLInputElement>('input[name="same_uuid"]')!;
    const other = container.querySelector<HTMLInputElement>('input[name="other_uuid"]')!;
    const initial = first.value;

    expect(initial).toMatch(/^[0-9a-f-]{36}$/);
    expect(same.value).toBe(initial);
    expect(other.value).not.toBe(initial);

    fireEvent.submit(screen.getByRole("form", { name: "Create records" }));

    await waitFor(() => expect(requests).toHaveLength(1));
    await waitFor(() => expect(first.value).not.toBe(initial));
    expect(same.value).toBe(first.value);
    expect(other.value).not.toBe(first.value);
  });

  test("keeps UUIDs stable after a failed submission", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({
      ok: false,
      status: 422,
      json: () => Promise.resolve({ error: "Form validation failed" }),
    } as Response)));

    const { container } = render(<ResourceRenderer resource={uuidResource} />);
    const first = container.querySelector<HTMLInputElement>('input[name="first_uuid"]')!;
    const initial = first.value;

    fireEvent.submit(screen.getByRole("form", { name: "Create records" }));

    await screen.findByRole("alert");
    expect(first.value).toBe(initial);
  });

  test("submits file fields as multipart data", async () => {
    const requests: RequestInit[] = [];
    vi.stubGlobal("fetch", vi.fn((_input: string | URL | Request, init?: RequestInit) => {
      requests.push(init ?? {});
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ type: "bank_statement_import", tables: [] }),
      } as Response);
    }));

    render(<ResourceRenderer resource={resource} />);
    const input = screen.getByLabelText("Statement") as HTMLInputElement;
    const file = new File(["xlsx"], "statement.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    const transfer = new DataTransfer();
    transfer.items.add(file);
    fireEvent.change(input, { target: { files: transfer.files } });
    fireEvent.submit(screen.getByRole("form", { name: "Import statement" }));

    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]!.headers).toBeUndefined();
    expect(requests[0]!.body).toBeInstanceOf(FormData);
    const body = requests[0]!.body as FormData;
    expect(body.get("type")).toBe("bank_statement_import");
    expect(body.get("tables")).toBeInstanceOf(File);
    expect((body.get("tables") as File).name).toBe("statement.xlsx");
  });
});
