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

test("mirrors input values across Happy DOM without losing the browser selection", async () => {
  const HostEvent = Event;
  const root = document.createElement("section");
  let dispatch: Awaited<ReturnType<typeof import("./resource-worker-entry").run>>;
  const { update, close } = connectResourceDOM(root, event => dispatch(event));
  for (const name of ["MutationObserver", "HTMLElement", "Element", "Node", "Event", "CustomEvent"] as const) {
    vi.stubGlobal(name, globalThis[name]);
  }
  try {
    const { createDOM } = await import("./resource-dom-environment");
    const { observe, window: dom } = await createDOM(vi.fn());
    const field = dom.document.createElement("input");
    field.value = "ac";
    dom.document.body.append(field);
    dispatch = observe(async records => update(records));
    const input = root.querySelector("input")!;
    expect(input.value).toBe("ac");
    input.value = "abc";
    input.setSelectionRange(2, 2);
    input.dispatchEvent(new HostEvent("input", { bubbles: true }));
    expect(field.value).toBe("abc");
    field.value = "abc";
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(input.selectionStart).toBe(2);
    field.value = "";
    await vi.waitFor(() => expect(input.value).toBe(""));
  } finally {
    close();
    vi.unstubAllGlobals();
  }
});

test("keeps sibling positions and click paths when a catalog expands, replaces and collapses", async () => {
  const root = document.createElement("section");
  let dispatch: ReturnType<Awaited<ReturnType<typeof import("./resource-dom-environment").createDOM>>["observe"]>;
  const {update,close} = connectResourceDOM(root,event=>dispatch(event));
  for (const name of ["MutationObserver","HTMLElement","Element","Node","Event","CustomEvent"] as const) {
    vi.stubGlobal(name,globalThis[name]);
  }
  try {
    const {createDOM} = await import("./resource-dom-environment");
    const {observe,window:dom} = await createDOM(vi.fn());
    const body = dom.document.body;
    const label = dom.document.createElement("button");
    label.textContent = "open";
    body.append(label);
    dispatch = observe(async records => update(records));
    const child = dom.document.createElement("button");
    child.textContent = "table";
    const clicked = vi.fn();
    child.addEventListener("click",clicked);
    body.append(child);
    await vi.waitFor(() => expect(root.textContent).toBe("opentable"));
    root.querySelectorAll("button")[1]!.click();
    expect(clicked).toHaveBeenCalledOnce();
    child.remove();
    await vi.waitFor(() => expect(root.textContent).toBe("open"));
    expect(root.querySelector("button")).toBeTruthy();
  } finally { close(); vi.unstubAllGlobals(); }
});

test("mirrors a large grid without exceeding the host mutation limit", async () => {
  const root = document.createElement("section");
  const {update,close} = connectResourceDOM(root,vi.fn());
  for (const name of ["MutationObserver","HTMLElement","Element","Node","Event","CustomEvent"] as const) {
    vi.stubGlobal(name,globalThis[name]);
  }
  try {
    const {createDOM} = await import("./resource-dom-environment");
    const {observe,window:dom} = await createDOM(vi.fn());
    const grid = dom.document.createElement("section");
    for(let i=0;i<200;i++){
      const row = dom.document.createElement("div");
      row.textContent = String(i)+"x".repeat(600);
      grid.append(row);
    }
    dom.document.body.append(grid);
    const sizes:number[]=[];
    observe(async records => {
      sizes.push(JSON.stringify(records).length);
      if (sizes.at(-1)! <= 100000) update(records);
    });
    expect(Math.max(...sizes)).toBeLessThanOrEqual(100000);
    expect(root.textContent).toBe(grid.textContent);
  } finally { close(); vi.unstubAllGlobals(); }
});

test("moving an existing sibling preserves the native node and simultaneous child changes", async () => {
  const root = document.createElement("section");
  const click = vi.fn();
  const {update,close} = connectResourceDOM(root,click);
  for (const name of ["MutationObserver","HTMLElement","Element","Node","Event","CustomEvent"] as const) {
    vi.stubGlobal(name,globalThis[name]);
  }
  try {
    const {createDOM} = await import("./resource-dom-environment");
    const {observe,window:dom} = await createDOM(vi.fn());
    const body = dom.document.body;
    body.innerHTML = "<article>A</article><article>B</article>";
    observe(async records => update(records));
    const b = root.lastChild;
    const original = body.lastChild!;
    body.insertBefore(original,body.firstChild);
    original.appendChild(dom.document.createElement("button")).textContent = "changed";
    await vi.waitFor(() => expect(root.textContent).toBe("BchangedA"));
    expect(root.firstChild === b).toBe(true);
    root.querySelector("button")!.click();
    expect(click.mock.lastCall?.[0].path).toEqual([0,1]);
  } finally { close(); vi.unstubAllGlobals(); }
});
