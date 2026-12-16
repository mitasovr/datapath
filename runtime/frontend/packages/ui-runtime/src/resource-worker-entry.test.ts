// @vitest-environment happy-dom
import { expect, test, vi } from "vitest";
import { connectResourceDOM } from "./resource-worker-dom";

vi.mock("@quilted/threads", () => ({
  ThreadWebWorker: { self: { export: vi.fn() } },
}));

test("forwards listeners added before and after mount, including removal", async () => {
  const root = document.createElement("section");
  const { update, close } = connectResourceDOM(root, (event) => dispatch(event));
  let dispatch: Awaited<ReturnType<typeof import("./resource-worker-entry").run>>;
  for (const name of ["MutationObserver", "HTMLElement", "Element"] as const) {
    vi.stubGlobal(name, globalThis[name]);
  }
  try {
    const { run } = await import("./resource-worker-entry");
    dispatch = await run(`
      const button = document.createElement("button");
      const nested = document.createElement("span");
      nested.textContent = "0";
      button.append(nested);
      let count = 0;
      const second = (event) => {
        button.textContent += event.type;
        button.removeEventListener("dblclick", second);
      };
      document.body.addEventListener("click", (event) => {
        button.textContent = event.target.localName + (++count);
        button.addEventListener("dblclick", second);
      });
      document.body.append(button);
    `, async (records) => update(records));
    const button = root.querySelector("button")!;
    button.querySelector("span")!.click();
    await vi.waitFor(() => expect(button.textContent).toBe("span1"));
    button.dispatchEvent(new Event("dblclick"));
    await vi.waitFor(() => expect(button.textContent).toBe("span1dblclick"));
    button.dispatchEvent(new Event("dblclick"));
    expect(button.textContent).toBe("span1dblclick");
  } finally {
    close();
    vi.unstubAllGlobals();
  }
});
