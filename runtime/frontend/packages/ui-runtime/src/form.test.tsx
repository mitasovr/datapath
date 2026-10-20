// @vitest-environment happy-dom

import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceRenderer } from "./index.js";

const resource: CompiledResource = {
  id: "banking",
  queries: {},
  visualizations: {},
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

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Form", () => {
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
