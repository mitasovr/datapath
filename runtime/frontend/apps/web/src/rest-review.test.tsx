// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, fireEvent, waitFor } from "@testing-library/react";
import { RestReview } from "./rest-review";

afterEach(cleanup);

function setup(ok: boolean, authenticated = false) {
  const preview = vi.fn().mockResolvedValue({ ticket: "one", request: "GET /orders" });
  const testRequest = vi.fn().mockResolvedValue({
    ok, ticket: "two", request: "GET /orders", response: "<img src=oops> HTTP " + (ok ? 200 : 401),
  });
  const activate = vi.fn().mockResolvedValue(undefined);
  const close = vi.fn();
  const view = render(<RestReview connection={{ resource: "sales", name: "north", schema: "crm_north",
    domain: "api.example.org", secretLabel: authenticated ? "Key" : undefined,
    spec: { tables: { orders: { list: { path: "/orders", filters: { customer_id: {eq:"customer"} } } } } } }}
    preview={preview} testRequest={testRequest} activate={activate} close={close} />);
  return { view, preview, testRequest, activate, close };
}

test("no implicit test or activation, explicit domain consent, inert response", async () => {
  const { view, preview, testRequest, activate } = setup(true);
  expect(preview).not.toHaveBeenCalled();
  expect(view.container.textContent).toContain("customer_id");
  fireEvent.click(view.getByText("Preview request"));
  await view.findByText("GET /orders");
  expect(testRequest).not.toHaveBeenCalled();
  expect(view.queryByText("Activate")).toBeNull();
  fireEvent.click(view.getByText("Allow one request"));
  await view.findByText(/HTTP 200/);
  expect(testRequest).toHaveBeenCalledWith("one");
  expect(view.container.querySelector("img")).toBeNull();
  expect(activate).not.toHaveBeenCalled();
  const button = view.getByText("Activate") as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.click(view.getByRole("checkbox"));
  fireEvent.click(button);
  await waitFor(() => expect(activate).toHaveBeenCalledWith("two"));
});

test("editing invalidates the check and failed tests never enable access", async () => {
  const { view, testRequest } = setup(false, true);
  expect(view.getByLabelText("Key").getAttribute("type")).toBe("password");
  fireEvent.change(view.getByLabelText("Key"), {target:{value:"sample"}});
  fireEvent.click(view.getByText("Preview request"));
  await view.findByText("GET /orders");
  fireEvent.change(view.getByLabelText("Domain"), {target:{value:"another.example.org"}});
  expect(view.queryByText("Allow one request")).toBeNull();
  expect(testRequest).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Preview request"));
  fireEvent.click(await view.findByText("Allow one request"));
  await view.findByText(/HTTP 401/);
  expect(view.queryByText("Activate")).toBeNull();
  expect(view.queryByText("Allow one request")).toBeNull();
});
