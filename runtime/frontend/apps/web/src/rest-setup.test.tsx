// @vitest-environment happy-dom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { fireEvent, cleanup, render, waitFor } from "@testing-library/react";
import { RestSetup } from "./rest-setup";

afterEach(() => {cleanup(); vi.unstubAllGlobals();});

test("host alone issues scoped requests and reloads the feed only after activation", async () => {
  const values = [
    { connections: [{name:"algolia", schema:"hn", resource:"hacker_news", domain:"hn.algolia.com",
      active:false, spec:{tables:{front_page:{list:{path:"/api/v1/search"}}}}}] },
    {ticket:"a",request:"GET /api/v1/search"}, {ticket:"b",ok:true,request:"GET /api/v1/search",response:"200 OK"},
    {active:true}
  ];
  const fetch = vi.fn(async (_url:string,_options:RequestInit) => Response.json(values.shift()));
  vi.stubGlobal("fetch",fetch);
  const refresh = vi.fn();
  const view = render(<RestSetup resource="hacker_news" refresh={refresh}/>);
  fireEvent.click(await view.findByText("Connect algolia"));
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(view.getByText("Preview request"));
  fireEvent.click(await view.findByText("Allow one request"));
  fireEvent.click(await view.findByRole("checkbox"));
  expect(refresh).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Activate"));
  await waitFor(()=>expect(refresh).toHaveBeenCalledOnce());
  expect(fetch.mock.calls.map(([url,options])=>{
    expect(url).toBe("/api/rest-connections");
    expect(options.method).toBe("POST");
    expect(options.redirect).toBe("error");
    expect(options.credentials).toBe("same-origin");
    expect(options.mode).toBe("same-origin");
    expect(new Headers(options.headers).has("Authorization")).toBe(false);
    expect(new Headers(options.headers).get("content-type")).toBe("application/json");
    expect(new Headers(options.headers).has("X-Datapath-Setup")).toBe(false);
    const body = JSON.parse(String(options.body));
    expect(body.resource).toBe("hacker_news");
    return body.action;
  })).toEqual(["list","preview","test","activate"]);
});

test("activation in another tab cannot be inferred from prefill", async () => {
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response("", {status:403})));
  const view=render(<RestSetup resource="sales" refresh={vi.fn()}/>);
  await view.findByRole("alert");
  expect(view.queryByText("Activate")).toBeNull();
});

test("retry shows progress and the outcome of each settings request", async () => {
  let finish!: (response: Response) => void;
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response("sensitive", {status:503}))
    .mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(Response.json({connections:[{name:"algolia", schema:"hn", active:false}]}));
  vi.stubGlobal("fetch", fetch);
  const view = render(<RestSetup resource="hacker_news" refresh={vi.fn()} />);
  const alert = await view.findByRole("alert");
  expect(alert.textContent).toContain("HTTP 503");
  expect(alert.textContent).not.toContain("sensitive");
  fireEvent.click(view.getByText("Retry"));
  expect((await view.findByRole("status")).textContent).toContain("Retrying");
  expect(view.queryByText("Retry")).toBeNull();
  finish(new Response("", {status:503}));
  expect((await view.findByRole("alert")).textContent).toContain("Attempt 2");
  fireEvent.click(view.getByText("Retry"));
  await view.findByText("Connect algolia");
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(view.queryByRole("alert")).toBeNull();
});

test("a proxy authentication failure prompts reauthentication without echoing a challenge", async () => {
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response("private", {status:401})));
  const view=render(<RestSetup resource="sales" refresh={vi.fn()}/>);
  const alert=await view.findByRole("alert");
  expect(alert.textContent).toContain("HTTP 401");
  expect(alert.textContent).toContain("Sign in");
  expect(alert.textContent).not.toContain("private");
});

test("a forbidden setup request works behind a proxy without exposing the server reply", async () => {
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response("private", {status:403})));
  const view=render(<RestSetup resource="sales" refresh={vi.fn()}/>);
  const alert=await view.findByRole("alert");
  expect(alert.textContent).toContain("HTTP 403");
  expect(alert.textContent).not.toMatch(/localhost|127\.0\.0\.1/);
  expect(view.getByText("Retry")).toBeTruthy();
  expect(alert.textContent).not.toContain("private");
});

test("an invalid gateway response cannot leave an empty setup bar", async () => {
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(Response.json({})));
  const view=render(<RestSetup resource="sales" refresh={vi.fn()}/>);
  expect((await view.findByRole("alert")).textContent).toContain("Unexpected");
  expect(view.getByText("Retry")).toBeTruthy();
});
