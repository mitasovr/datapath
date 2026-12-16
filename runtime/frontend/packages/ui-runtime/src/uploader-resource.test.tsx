// @vitest-environment happy-dom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Uploader } from "../../../../../examples/ui-vega/.datapath/resources/uploader/ui/Uploader";

afterEach(cleanup);

test("only sends the selected file once, clears after success", async () => {
  let finish!: () => void;
  const submit = vi.fn(() => new Promise<void>(resolve => { finish = resolve; }));
  render(<Uploader submit={submit}/>);
  const button = screen.getByText("Upload");
  fireEvent.click(button);
  expect(submit).not.toHaveBeenCalled();
  const input = screen.getByLabelText("File");
  expect(input.getAttribute("accept")).toBe(".csv,.tsv,.xls,.xlsx,.pdf");
  fireEvent.change(input, {target:{files:[new File(["a"],"report.csv")]}});
  fireEvent.click(button);
  fireEvent.click(button);
  expect(submit).toHaveBeenCalledTimes(1);
  finish();
  expect((await screen.findByRole("status")).textContent).toContain("report.csv");
  expect(screen.getByLabelText("File")).not.toBe(input);
});

test("shows the server error and allows retry", async () => {
  const submit = vi.fn().mockRejectedValueOnce(new Error("Duplicate upload")).mockResolvedValueOnce(undefined);
  render(<Uploader submit={submit}/>);
  fireEvent.change(screen.getByLabelText("File"), {target:{files:[new File(["a"],"report.csv")]}});
  fireEvent.click(screen.getByText("Upload"));
  expect((await screen.findByRole("alert")).textContent).toContain("Duplicate");
  fireEvent.click(screen.getByText("Upload"));
  await screen.findByRole("status");
  expect(submit).toHaveBeenCalledTimes(2);
});
