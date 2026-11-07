// @vitest-environment happy-dom
import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { UploadQueue } from "./upload-queue.js";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("opens the selected job and displays extracted cells", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
    ok: true,
    json: async () => url.includes("jobId=")
      ? { tables: [{ name: "Sheet", columns: ["Amount"], rows: [[42]], totalRows: 1 }] }
      : { items: [{ jobId: "job-1", name: "statement.xls", stage: "completed" }] },
  })));
  render(<UploadQueue props={{ resourceId: "banking" }} />);
  fireEvent.click(await screen.findByRole("button", { name: "statement.xls" }));
  expect(await screen.findByRole("cell", { name: "42" })).toBeTruthy();
});

test("refresh recovers from a queue error and shows the current stage", async () => {
  const fetchQueue = vi.fn()
    .mockResolvedValueOnce({ ok: false, status: 503 })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ items: [{ jobId: "job-1", name: "statement.xls", stage: "needs_input" }] }),
    });
  vi.stubGlobal("fetch", fetchQueue);
  render(<UploadQueue props={{ resourceId: "banking" }} />);
  expect((await screen.findByRole("alert")).textContent).toContain("503");
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  expect(await screen.findByText("needs input")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a late detail response cannot replace the selected upload", async () => {
  const detail = (amount: number) => ({
    ok: true,
    json: async () => ({ tables: [{ name: "Sheet", columns: ["Amount"], rows: [[amount]], totalRows: 1 }] }),
  });
  let finishFirst!: (response: ReturnType<typeof detail>) => void;
  const first = new Promise<ReturnType<typeof detail>>((resolve) => { finishFirst = resolve; });
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const job = new URL(url, "http://localhost").searchParams.get("jobId");
    if (job === "job-1") return first;
    if (job === "job-2") return detail(24);
    return { ok: true, json: async () => ({
      items: [
        { jobId: "job-1", name: "first.xls", stage: "completed" },
        { jobId: "job-2", name: "second.xls", stage: "completed" },
      ],
    }) };
  }));
  render(<UploadQueue props={{ resourceId: "banking" }} />);
  fireEvent.click(await screen.findByRole("button", { name: "first.xls" }));
  fireEvent.click(screen.getByRole("button", { name: "second.xls" }));
  expect(await screen.findByRole("cell", { name: "24" })).toBeTruthy();
  await act(async () => finishFirst(detail(42)));
  expect(screen.queryByRole("cell", { name: "42" })).toBeNull();
  expect(screen.getByRole("button", { name: "second.xls", pressed: true })).toBeTruthy();
});
