// @vitest-environment happy-dom
import { expect, test, vi } from "vitest";
import { DOMRemoteReceiver } from "@remote-dom/core/receivers";
import { ROOT_ID } from "@remote-dom/core";
import { connectResourceDOM } from "./resource-worker-dom";

test("updates native nodes and routes clicks through root delegation", () => {
  const root = document.createElement("section");
  const click = vi.fn();
  const { receiver, update, close } = connectResourceDOM(root, click);
  expect(receiver).toBeInstanceOf(DOMRemoteReceiver);
  expect(receiver.root).toBe(root);
  update([[0, ROOT_ID, {
    type: 1, id: "b", element: "button", children: [{ type: 3, id: "t", data: "0" }],
  }, 0]]);
  const button = root.querySelector("button")!;
  button.click();
  expect(click).toHaveBeenCalledOnce();
  update([[2, "t", "<b>1</b>"]]);
  expect(root.firstChild).toBe(button);
  expect(button.textContent).toBe("<b>1</b>");
  expect(button.childElementCount).toBe(0);
  update([[1, ROOT_ID, 0]]);
  expect(root.childNodes).toHaveLength(0);
  close();
});

test("filters forbidden subtrees and fields without shifting sibling indices", () => {
  const root = document.createElement("section");
  const click = vi.fn();
  const { update } = connectResourceDOM(root, click);
  const blocked = { type: 1, id: "s", element: "script", children: [{ type: 3, id: "x", data: "hidden" }] };
  update([[0, ROOT_ID, {
    type: 1, id: "parent", element: "div", children: [
      blocked,
      { type: 1, id: "a", element: "a", attributes: { href: "/private", title: "safe" }, children: [] },
      { type: 1, id: "b", element: "button", attributes: { onclick: "bad", type: "submit" },
        children: [{ type: 3, id: "t", data: "ok" }] },
    ],
  }, 0]]);
  expect(root.querySelector("script, [href], [onclick]")).toBeNull();
  expect(root.querySelector("a")?.title).toBe("safe");
  expect(root.textContent).toBe("ok");
  update([[2, "x", "hidden"], [0, "s", blocked, 0], [1, "parent", 1],
    [3, "b", "onclick", "bad", 2], [3, "b", "title", "updated", 2], [2, "t", "next"]]);
  expect(root.querySelector("a, [onclick]")).toBeNull();
  const button = root.querySelector("button")!;
  expect(button.type).toBe("button");
  expect(button.title).toBe("updated");
  expect(root.textContent).toBe("next");
  button.click();
  expect(click).toHaveBeenCalledOnce();
});

test("renders inline SVG geometry and filters active content on insert and update", () => {
  const root = document.createElement("section");
  const { update } = connectResourceDOM(root, vi.fn());
  const shape = (element: string, attributes = {}) => ({
    type: 1, id: element, element, attributes, children: [],
  });
  update([[0, ROOT_ID, {
    ...shape("svg", { viewBox: "0 0 24 24", onload: "bad" }),
    children: [
      shape("path", { d: "M0 0L10 10", stroke: "currentColor", fill: "url(/bad)" }),
      ...["script", "image", "use", "foreignObject", "animate", "style", "a"].map(tag => shape(tag)),
    ],
  }, 0]]);
  const svg = root.querySelector("svg")!;
  expect(svg.namespaceURI).toBe("http://www.w3.org/2000/svg");
  expect(svg.getAttribute("viewBox")).toBe("0 0 24 24");
  expect(svg.children).toHaveLength(1);
  expect(svg.firstElementChild?.getAttribute("stroke")).toBe("currentColor");
  expect(root.querySelector("[onload],[fill]")).toBeNull();
  update([[0, "svg", shape("rect", { width: "10", height: "5" }), 1],
    [3, "rect", "fill", "#abc", 2], [3, "rect", "fill", "url(https://example.org)", 2],
    [3, "rect", "href", "/bad", 2], [3, "rect", "style", "background:red", 2]]);
  const rect = svg.querySelector("rect")!;
  expect(rect.namespaceURI).toBe(svg.namespaceURI);
  expect(rect.getAttribute("fill")).toBe("#abc");
  expect(root.querySelector("[href],[style]")).toBeNull();
});

test("only text inputs echo current edits and ignore stale worker replies", () => {
  const root = document.createElement("section");
  const send = vi.fn();
  const { update, close } = connectResourceDOM(root, send);
  update([[0, ROOT_ID, { id: "field", type: 1, element: "input",
    attributes: { type: "file", name: "secret", form: "foreign", "data-text": '[0,"initial"]' }, children: [] }, 0]]);
  const input = root.querySelector("input")!;
  expect(input.type).toBe("text");
  expect(input.hasAttribute("form")).toBe(false);
  expect(input.value).toBe("initial");
  for (const value of ["a","ab"]) {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  expect(send.mock.lastCall?.[0]).toMatchObject({ type: "input", value: "ab", revision: 2 });
  update([[3, "field", "data-text", '[1,"A"]']]);
  expect(input.value).toBe("ab");
  update([[3, "field", "data-text", '[2,"AB"]']]);
  expect(input.value).toBe("AB");
  close();
});

test("file selection is scoped to the mounted input and only exposes a handle and name", () => {
  const root = document.createElement("section");
  const send = vi.fn();
  const dom = connectResourceDOM(root, send, undefined, true);
  dom.update([[0, ROOT_ID, {type:1,id:"f",element:"input",attributes:{type:"file",accept:".csv,.pdf"},children:[]},0]]);
  const input = root.querySelector("input")!;
  expect(input.type).toBe("file");
  const file = new File(["private"],"a.csv");
  Object.defineProperty(input,"files",{value:[file]});
  input.dispatchEvent(new Event("change",{bubbles:true}));
  const {selection} = send.mock.calls[0]![0];
  expect(selection).toEqual({key:expect.any(String),name:"a.csv"});
  expect(dom.file(selection.key)).toBe(file);
  dom.update([[1,ROOT_ID,0]]);
  expect(dom.file(selection.key)).toBeUndefined();
  dom.close();
});

test("composed placement clicks reach the inner receiver without activating an enclosing page link", () => {
  const root = document.createElement("div");
  document.body.append(root);
  const outer = vi.fn(), inner = vi.fn();
  const page = connectResourceDOM(root, outer, () => "/");
  page.update([[0, ROOT_ID, {id:"link",type:1,element:"a",attributes:{href:"/"},children:[
    {id:"slot",type:1,element:"span",attributes:{"data-dp-slot":"actions"},children:[]},
  ]},0]]);
  const host = root.querySelector("span")!;
  const child = document.createElement("div");
  host.attachShadow({mode:"open"}).append(child);
  const output = connectResourceDOM(child, inner);
  output.update([[0, ROOT_ID, {id:"text",type:1,element:"strong",children:[]},0]]);
  try {
    const click = new MouseEvent("click", {bubbles:true, cancelable:true, composed:true});
    child.querySelector("strong")!.dispatchEvent(click);
    expect(inner).toHaveBeenCalledOnce();
    expect(outer).not.toHaveBeenCalled();
    expect(click.defaultPrevented).toBe(true);
    const tab = new KeyboardEvent("keydown", {key:"Tab", bubbles:true, cancelable:true, composed:true});
    child.querySelector("strong")!.dispatchEvent(tab);
    expect(tab.defaultPrevented).toBe(false);
  } finally {
    output.close();
    page.close();
    root.remove();
  }
});

test("a move cannot import another parent's children or use a bad position", () => {
  const root = document.createElement("section");
  const {update,close} = connectResourceDOM(root,vi.fn());
  update([[0,ROOT_ID,{type:1,id:"parent",element:"div",children:[
    {type:3,id:"a",data:"A"}, {type:3,id:"b",data:"B"},
  ]},0], [0,ROOT_ID,{type:3,id:"c",data:"C"},1]]);
  update([["move","parent","c",0], ["move","parent","b",-1],
    ["move","parent","a",9], ["move",ROOT_ID,"b",0]]);
  expect(root.innerHTML).toBe("<div>AB</div>C");
  update([["move","parent","b",0],[1,"parent",1]]);
  expect(root.innerHTML).toBe("<div>B</div>C");
  close();
});
