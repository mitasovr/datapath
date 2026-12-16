// @vitest-environment happy-dom
import { expect, test, vi } from "vitest";
import { connectResourceDOM } from "./resource-worker-dom";

test("forwards listeners added before and after mount, including removal", async () => {
  const HostEvent = Event;
  const root = document.createElement("section");
  const { update, close } = connectResourceDOM(root, (event) => dispatch(event));
  let dispatch: Awaited<ReturnType<typeof import("./resource-worker-entry").run>>;
  for (const name of ["MutationObserver", "HTMLElement", "Element", "Node", "Event", "CustomEvent"] as const) {
    vi.stubGlobal(name, globalThis[name]);
  }
  try {
    const { createDOM } = await import("./resource-dom-environment");
    const { observe, window: dom } = await createDOM(vi.fn());
    const mount = (document: Document) => {
      const button = document.createElement("button");
      const nested = document.createElement("span");
      nested.textContent = "0";
      button.append(nested);
      let count = 0;
      const second = (event: Event) => {
        button.textContent += event.type;
        button.removeEventListener("dblclick", second);
      };
      document.body.addEventListener("click", (event) => {
        button.textContent = (event.target as Element).localName + (++count);
        button.addEventListener("dblclick", second);
      });
      document.body.append(button);
    };
    mount(dom.document as unknown as Document);
    dispatch = observe(async records => update(records));
    const button = root.querySelector("button")!;
    button.querySelector("span")!.click();
    await vi.waitFor(() => expect(button.textContent).toBe("span1"));
    button.dispatchEvent(new HostEvent("dblclick"));
    await vi.waitFor(() => expect(button.textContent).toBe("span1dblclick"));
    button.dispatchEvent(new HostEvent("dblclick"));
    expect(button.textContent).toBe("span1dblclick");
  } finally {
    close();
    vi.unstubAllGlobals();
  }
});
