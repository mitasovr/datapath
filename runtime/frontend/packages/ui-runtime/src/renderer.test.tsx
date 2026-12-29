// @vitest-environment happy-dom
import React from "react";
import {expect, test, vi} from "vitest";
import {render} from "@testing-library/react";
import {ResourceRenderer} from "./index";
import {createBrowserRouterAdapter} from "./router";

vi.mock("./resource-worker-view", async importOriginal => ({
  ...await importOriginal<typeof import("./resource-worker-view")>(),
  ResourceWorker: ({props}: {props:{source:string}}) => <main>{props.source}</main>,
}));

test("mounts the resource script on nested routes and reports unknown routes", () => {
  const resource = {
    id:"example", ui:{source:"detail"}, queries:{},
    routes:{version:1 as const, root:{id:"home",children:[
      {id:"detail",path:"detail"},
    ]}},
  };
  window.history.replaceState(null,"","/detail");
  const router = createBrowserRouterAdapter(window);
  const view = render(<ResourceRenderer resource={resource} router={router}/>);
  expect(view.container.textContent).toBe("detail");
  view.unmount();
  window.history.replaceState(null,"","/unknown");
  const missing = render(<ResourceRenderer resource={resource} router={router}/>);
  expect(missing.getByRole("alert").textContent).toContain("Route not found");
  missing.unmount();
});

test("shows the no-UI placeholder only for an absent interface", () => {
  window.history.replaceState(null, "", "/");
  const router = createBrowserRouterAdapter(window);
  const root = {id: "wrapper", queries: {}};
  const view = render(<ResourceRenderer resource={root} router={router}/>);
  expect(view.container.textContent).toBe("This resource has no UI");
  expect(view.queryByRole("main")).toBeNull();
  view.rerender(<ResourceRenderer resource={{...root, ui: {source: 42 as unknown as string}}} router={router}/>);
  expect(view.getByRole("alert").textContent).toContain("Invalid resource interface");
  view.unmount();
});
