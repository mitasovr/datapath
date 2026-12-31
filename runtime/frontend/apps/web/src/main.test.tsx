// @vitest-environment happy-dom
import React from "react";
import ReactDOM from "react-dom/client";
import { expect, test, vi } from "vitest";
import { resourceRequest } from "../../../packages/ui-runtime/src/resource-fetch";

test("local startup and form submission do not contact an Airbyte setup service", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  const base = document.createElement("base");
  base.setAttribute("href", "/store/");
  document.head.append(base);
  history.replaceState(null, "", "/store/");
  const root = vi.spyOn(ReactDOM, "createRoot");
  const fetcher = vi.fn(async (url: string) => {
    if (url === "/store/runtime/revision.json") return Response.json({revision:"one", index:"index.json"});
    if (url === "/store/runtime/index.json") return Response.json({
      defaultResource:"catalog", resources:[{id:"catalog", file:"catalog.json", isDefault:true}],
    });
    if (url === "/store/runtime/catalog.json") return Response.json({id:"catalog"});
    if (url === "/store/api/forms") return Response.json({});
    return new Response("", {status: 404});
  });
  const wake = vi.fn();
  window.addEventListener("datapath:form-accepted", wake);
  vi.stubGlobal("React", React);
  vi.stubGlobal("fetch", fetcher);
  try {
    await import("./main");
    await vi.waitFor(() => expect(document.body.textContent).toContain("This resource has no UI"));
    const send = resourceRequest([], new AbortController().signal, ["refresh"]);
    const response = await send({url:"/api/forms", method:"POST", body:JSON.stringify({type:"refresh"})});
    expect(response.status).toBe(200);
    expect(fetcher.mock.calls.map(([url]) => url)).not.toContainEqual(expect.stringMatching(/connection-port\.json|\/setup$/));
    expect(wake).not.toHaveBeenCalled();
  } finally {
    root.mock.results[0]?.value?.unmount();
    root.mockRestore();
    history.replaceState(null, "", "/");
    base.remove();
    window.removeEventListener("datapath:form-accepted", wake);
    vi.unstubAllGlobals();
  }
});
