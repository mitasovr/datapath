// @vitest-environment happy-dom
import React from "react";
import { expect, test, vi } from "vitest";
import { render, fireEvent, waitFor } from "@testing-library/react";
import { ConnectionForm } from "./connection";

test("nested secret, resource defaults, retry and cancellation", async () => {
  const answer = vi.fn().mockRejectedValue(new Error("private diagnostic"));
  const prompt = { id:"1", resource:"bank", name:"feed", defaults:{auth:{key:"initial"}}, schema:{
    type:"object", properties:{auth:{type:"object",properties:{key:{type:"string",airbyte_secret:true}}}}
  }};
  const view = render(<ConnectionForm prompt={prompt} answer={answer}/>);
  const secret = view.container.querySelector('input[id$="_key"]')!;
  expect(secret.getAttribute("type")).toBe("text");
  expect(view.queryByLabelText("Owner code")).toBeNull();
  expect((secret as HTMLInputElement).value).toBe("initial");
  fireEvent.change(secret,{target:{value:"abc"}});
  fireEvent.click(view.getByText("Validate & Save"));
  await waitFor(()=>expect(answer).toHaveBeenCalledWith({auth:{key:"abc"}}));
  expect((await view.findByRole("alert")).textContent).toContain("Check your settings");
  expect(view.container.textContent).not.toContain("private diagnostic");
  answer.mockResolvedValue(undefined);
  fireEvent.click(view.getByText("Cancel"));
  expect(answer).toHaveBeenCalledWith(null);
});

test("Airbyte credentials oneOf preserves discriminator and multiline input", async () => {
  const answer = vi.fn().mockResolvedValue(undefined);
  const prompt = { id:"2", resource:"api", name:"feed", defaults:{}, schema:{
    type:"object", required:["auth"], properties:{auth:{type:"object",oneOf:[
      {title:"Token",type:"object",required:["method","token"],properties:{
        method:{type:"string",const:"token"}, token:{type:"string",format:"password",airbyte_secret:true}}},
      {title:"Certificate",type:"object",required:["method","pem"],properties:{
        method:{type:"string",const:"pem"}, pem:{type:"string",multiline:true}}}
    ]}}
  }};
  const view = render(<ConnectionForm prompt={prompt} answer={answer}/>);
  const root = view.container;
  expect(root.querySelector('input[id$="_token"]')?.getAttribute("type")).toBe("text");
  expect(root.querySelector('input[id$="_method"]')?.getAttribute("type")).toBe("hidden");
  fireEvent.change(root.querySelector("select")!,{target:{value:"1"}});
  fireEvent.change(root.querySelector("textarea")!,{target:{value:"abc"}});
  fireEvent.click(root.querySelector("button[type=submit]")!);
  await waitFor(()=>expect(answer).toHaveBeenCalledWith({auth:{method:"pem",pem:"abc"}}));
});

test("host retrieves a pending request and dismisses on successful save", async () => {
  const { ConnectionSetup } = await import("./connection-setup");
  const prompt = { id:"active", resource:"host", name:"local", defaults:{path:"~/declared.db"},
    schema:{type:"object",properties:{path:{type:"string",airbyte_secret:true}},required:["path"]} };
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(45001))
    .mockResolvedValueOnce(Response.json(prompt))
    .mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValueOnce(Response.json(null));
  vi.stubGlobal("fetch",fetcher);
  const view = render(<ConnectionSetup/>);
  try {
    await waitFor(()=>expect(view.container.querySelector("dialog[open]")).toBeTruthy());
    expect(view.container.querySelector<HTMLInputElement>("#root_path")?.type).toBe("text");
    expect(view.container.querySelector<HTMLInputElement>("#root_path")?.value).toBe("~/declared.db");
    fireEvent.change(view.container.querySelector("#root_path")!, {target:{value:"/db"}});
    fireEvent.click(view.container.querySelector("button[type=submit]")!);
    await waitFor(()=>expect(view.container.querySelector("dialog")).toBeNull());
    expect(JSON.parse(fetcher.mock.calls[1]?.[1].body)).toEqual({after:null});
    expect(fetcher.mock.calls[3]?.[0]).toBe("http://127.0.0.1:45001/setup");
    expect(JSON.parse(fetcher.mock.calls[3]?.[1].body)).toEqual({id:"active",params:{path:"/db"}});
  } finally { view.unmount(); vi.unstubAllGlobals(); }
});

test("a successful form POST wakes the worker without exposing the form", async () => {
  const { resourceRequest } = await import("../../../packages/ui-runtime/src/resource-fetch");
  const wake = vi.fn();
  window.addEventListener("datapath:form-accepted", wake);
  vi.stubGlobal("fetch",vi.fn().mockResolvedValueOnce(new Response("",{status:400})).mockResolvedValueOnce(Response.json({})));
  try {
    const send = resourceRequest([], new AbortController().signal, ["refresh"]);
    const request = {url:"/api/forms",method:"POST",body:JSON.stringify({type:"refresh"})};
    await send(request);
    expect(wake).not.toHaveBeenCalled();
    await send(request);
    expect(wake).toHaveBeenCalledTimes(1);
    expect(wake.mock.calls[0]?.[0].detail).toBeUndefined();
  } finally { window.removeEventListener("datapath:form-accepted",wake); vi.unstubAllGlobals(); }
});
