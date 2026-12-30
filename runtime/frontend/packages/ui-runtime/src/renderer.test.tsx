// @vitest-environment happy-dom
import React from "react";
import {expect, test, vi} from "vitest";
import {render} from "@testing-library/react";
import {ResourceRenderer} from "./index";

vi.mock("./resource-worker-view", async importOriginal => ({
  ...await importOriginal<typeof import("./resource-worker-view")>(),
  ResourceWorker: ({props}: {props:{source:string}}) => <main>{props.source}</main>,
}));

test("passes an unknown page to the root UI", () => {
  window.history.replaceState(null, "", "/unlisted");
  const resource = {id:"example", ui:{source:"custom page"}, queries:{}};
  const view = render(<ResourceRenderer resource={resource}/>);
  expect(view.container.textContent).toBe("custom page");
  view.unmount();
});

test("shows the no-UI placeholder only for an absent interface", () => {
  window.history.replaceState(null, "", "/");
  const root = {id: "wrapper", queries: {}};
  const view = render(<ResourceRenderer resource={root}/>);
  expect(view.container.textContent).toBe("This resource has no UI");
  expect(view.queryByRole("main")).toBeNull();
  view.rerender(<ResourceRenderer resource={{...root, ui: {source: 42 as unknown as string}}}/>);
  expect(view.getByRole("alert").textContent).toContain("Invalid resource interface");
  view.unmount();
});
