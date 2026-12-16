// @vitest-environment happy-dom
import { expect, test, vi } from "vitest";
import { connectResourceDOM } from "./resource-worker-dom";

vi.mock("@quilted/threads", () => ({
  ThreadWebWorker: { self: { export: vi.fn() } },
}));

test("forwards listeners added before and after mount, including removal", async () => {
  const root = document.createElement("section");
  const { update, close } = connectResourceDOM(root);
  for (const name of ["MutationObserver", "HTMLElement", "Element"] as const) {
    vi.stubGlobal(name, globalThis[name]);
  }
  try {
    const { run } = await import("./resource-worker-entry");
    await run(`
      const button = document.createElement("button");
      button.textContent = "0";
      const second = (event) => {
        button.textContent += event.type;
        button.removeEventListener("dblclick", second);
      };
      button.addEventListener("click", () => {
        button.textContent = "1";
        button.addEventListener("dblclick", second);
      });
      document.body.append(button);
    `, async (records) => update(records));
    const button = root.querySelector("button")!;
    button.click();
    await vi.waitFor(() => expect(button.textContent).toBe("1"));
    button.dispatchEvent(new Event("dblclick"));
    await vi.waitFor(() => expect(button.textContent).toBe("1dblclick"));
    button.dispatchEvent(new Event("dblclick"));
    expect(button.textContent).toBe("1dblclick");
  } finally {
    close();
    vi.unstubAllGlobals();
  }
});
