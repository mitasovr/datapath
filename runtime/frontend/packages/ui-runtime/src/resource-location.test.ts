// @vitest-environment happy-dom
import { resourceLinkURL, slotLinkURL } from "./resource-location";
import { expect, test } from "vitest";
import { ROOT_ID } from "@remote-dom/core";
import { connectResourceDOM } from "./resource-worker-dom";
import { resourceURL, installLocation } from "./resource-location";

const base = "https://example.test/main?status=verified#one";
const safe = (href: string) => resourceURL(href, base, "main");

test("checks parsed origin, prefix boundaries, traversal and legacy resource overrides", () => {
  expect(safe("?x=1")).toBe("https://example.test/main?x=1");
  expect(safe("/main/child")).toBe("https://example.test/main/child");
  for (const url of ["//evil.test/main", "javascript:alert(1)", "/main2", "/main/../x",
    "/main/%2E%2e/x", "/main/%2f..%2fx", "?%72esource=other", "https://user@example.test/main",
    "https://example.test:444/main", "data:text/html,test"]) expect(safe(url)).toBeUndefined();
});

test("sanitizes anchor insertion and later changes", () => {
  const root = document.createElement("section");
  const dom = connectResourceDOM(root, () => {}, safe);
  dom.update([[0, ROOT_ID, { id: "a", type: 1, element: "a", attributes: { href: "/foreign" }, children: [] }, 0]]);
  const link = root.querySelector("a")!;
  expect(link.hasAttribute("href")).toBe(false);
  dom.update([[3, "a", "href", "?task=id"]]);
  expect(link.href).toBe(safe("?task=id"));
  dom.update([[3, "a", "href", "/main2"]]);
  expect(link.hasAttribute("href")).toBe(false);
  dom.close();
});

test("location starts with the snapshot, applies writes synchronously and follows host navigation", () => {
  const target = new EventTarget() as Window;
  const calls: string[] = [];
  const sync = installLocation(target, base, "main", (_from, href) => calls.push(href));
  expect(target.location.search).toBe("?status=verified");
  target.location.hash = "two";
  target.history.replaceState(null, "", "?x=2");
  expect(calls).toEqual([base.replace("#one", "#two"), safe("?x=2")]);
  expect(() => target.location.assign("/outside")).toThrow();
  let count = 0;
  target.addEventListener("popstate", () => count++);
  sync(base);
  expect(target.location.href).toBe(base);
  expect(count).toBe(1);
  expect(calls).toHaveLength(2);
});

test.each(["", "product", "org/product"])("root path stays relative to %s across writes and browser history", prefix => {
  const target = new EventTarget() as Window & {readonly resourcePath: string};
  const mount = "https://example.test" + (prefix ? "/" + prefix : "");
  const sync = installLocation(target, mount + "?initial", prefix, () => {});
  expect(target.resourcePath).toBe("/");
  expect(Reflect.set(target, "resourcePath", "/other")).toBe(false);
  target.history.pushState(null, "", mount + "/basket?active#items");
  expect(target.resourcePath).toBe("/basket");
  expect(target.location.pathname).toBe(new URL(mount + "/basket").pathname);
  target.history.replaceState(null, "", "product/Fern%20vase/");
  target.location.hash = "details";
  expect(target.resourcePath).toBe("/product/Fern%20vase/");
  const seen: string[] = [];
  target.addEventListener("popstate", () => seen.push(target.resourcePath));
  sync(mount + "/basket");
  sync(mount + "/api/forms");
  expect(seen).toEqual(["/basket"]);
  expect(target.resourcePath).toBe("/basket");
});

test("host rejects stale writes and never lets a worker leave its active prefix", async () => {
  const { ThreadMessagePort } = await import("@quilted/threads");
  const { startResourceWorker } = await import("./resource-worker");
  const { vi } = await import("vitest");
  const initial = window.location.href;
  window.history.replaceState(null, "", "/main");
  const { port1, port2 } = new MessageChannel();
  const updates: unknown[] = [];
  let bridge!: import("./resource-worker-entry").LocationBridge;
  ThreadMessagePort.export(port2, {
    async run(_source: string, _update: unknown, _request: unknown, api: typeof bridge) {
      bridge = api;
      return (message: unknown) => { updates.push(message); };
    },
  });
  vi.stubGlobal("Worker", class {
    constructor() { return Object.assign(port1, { terminate: () => port1.close() }); }
  });
  port1.start();
  port2.start();
  const worker = startResourceWorker("", () => {}, () => {}, [], [], "main");
  try {
    await vi.waitFor(() => expect(bridge).toBeDefined());
    const snapshot = await bridge.read();
    expect(snapshot.href).toBe(window.location.href);
    await bridge.write(snapshot.href, "/main-other", "push", snapshot.version);
    expect(window.location.href).toBe(snapshot.href);
    await vi.waitFor(() => expect(updates.length).toBe(1));
    const next = await bridge.read();
    await bridge.write(next.href, "/main/api/forms", "push", next.version);
    expect(window.location.href).toBe(snapshot.href);
    const active = await bridge.read();
    await bridge.write(active.href, "?x=1", "replace", active.version);
    expect(window.location.search).toBe("?x=1");
    window.history.replaceState(null, "", "/main?x=2");
    window.dispatchEvent(new Event("popstate"));
    await bridge.write(active.href, "?x=3", "push", active.version);
    expect(window.location.search).toBe("?x=2");
    window.history.replaceState(null, "", "/other");
    await bridge.write(window.location.href, "/main", "replace", next.version);
    expect(window.location.pathname).toBe("/other");
  } finally {
    worker.close();
    port2.close();
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", initial);
  }
});

test("root and nested mounts protect service endpoints and disallow sibling roots", () => {
  for (const prefix of ["", "org/news"]) {
    const root = "https://example.test/" + (prefix ? prefix + "/" : "");
    expect(resourceURL("?a=1", root, prefix)).toBe(root + "?a=1");
    expect(resourceURL("story/42", root, prefix)).toBe(root + "story/42");
    for (const path of ["graphql","%67raphql","api/forms","health","runtime/index.json","assets/x.js"]) {
      expect(resourceURL(path, root, prefix)).toBeUndefined();
    }
  }
  expect(resourceLinkURL("/tables", base, "main")).toBeUndefined();
});

test("external web links require a host dialog on insertion and updates", () => {
  const links = (href: string) => resourceLinkURL(href, base, "main");
  const root = document.createElement("section");
  document.body.append(root);
  const dom = connectResourceDOM(root, () => {}, links);
  const href = "https://outside.test/path?q=1#notes";
  dom.update([[0, ROOT_ID, { id: "a", type: 1, element: "a", attributes: {role: "button", href},
    children: [{id:"child", type:1, element:"span", children:[]}] }, 0]]);
  const link = root.querySelector("a")!;
  const modal = () => document.querySelector("dialog[open]");
  try {
    expect(safe(href)).toBeUndefined();
    expect(link.hasAttribute("href")).toBe(false);
    expect(link.getAttribute("role")).toBe("button");
    expect(link.tabIndex).toBe(0);
    link.querySelector("span")!.click();
    expect(modal()?.textContent).toContain(href);
    dom.update([[3, "a", "href", "/main"]]);
    expect(link.href).toBe(safe("/main"));
    expect(link.getAttribute("role")).toBe("button");
    expect(modal()?.querySelector("a")?.href).toBe(href);
    modal()!.querySelector("button")!.click();
    expect(modal()).toBeNull();
    dom.update([[3, "a", "href", "http://other.test"]]);
    expect(link.hasAttribute("href")).toBe(false);
    dom.update([[3, "a", "role", null]]);
    expect(link.getAttribute("role")).toBe("link");
    link.dispatchEvent(new KeyboardEvent("keydown", {key:"Enter", bubbles:true}));
    const ok = modal()!.querySelector("a")!;
    expect(ok.href).toBe("http://other.test/");
    expect(ok.target).toBe("_blank");
    expect(ok.rel).toBe("noopener noreferrer");
    ok.addEventListener("click", event => event.preventDefault());
    ok.click();
    expect(modal()).toBeNull();
    for (const bad of ["javascript:alert(1)", "data:text/html,test", "https://user@other.test", "/private", null]) {
      dom.update([[3, "a", "href", href], [3, "a", "href", bad]]);
      link.click();
      expect(modal()).toBeNull();
      expect(link.hasAttribute("href")).toBe(false);
    }
    dom.update([[3, "a", "href", href]]);
    link.click();
  } finally {
    dom.close();
    root.remove();
  }
  expect(modal()).toBeNull();
});

test("relative routes stay scoped while explicit destinations require confirmation", () => {
  const links = (href: string) => resourceLinkURL(href, base, "main");
  for (const href of ["#two", "?query=1", "/main/child", "./main"]) expect(links(href)).toBe(safe(href));
  for (const href of ["https://example.test/main", "//example.test/main",
    "//outside.test/path", "mailto:a@example.test", "tel:+123", "sample+app:open?x=1", "file:///tmp/project/",
    "vscode://file/Users/roman/My Project/", "  VSCode://file/tmp/x  "]) {
    expect(links(href), href).toEqual({external: new URL(href, base).href});
  }
  for (const href of ["JaVaScRiPt:alert(1)", "java\nscript:alert(1)", "data:text/html,test",
    "vbscript:example", "blob:https://example.test/id", "about:blank", "filesystem:https://example.test/x",
    "app://user:pass@host/path", "//user@outside.test", "/unknown", "https://example.test/main?resource=x"]) {
    expect(links(href), href).toBeUndefined();
  }
  expect(safe("vscode://file/tmp/x")).toBeUndefined();
});

test("app link dialog shows the exact URI and keeps it pinned until dismissed", () => {
  const root = document.createElement("section");
  document.body.append(root);
  const dom = connectResourceDOM(root, () => {}, href => resourceLinkURL(href, base, "main"));
  const href = "vscode://file/Users/roman/My%20Project/";
  try {
    dom.update([[0, ROOT_ID, { id: "app", type: 1, element: "a", attributes: {href}, children: [] }, 0]]);
    const link = root.querySelector("a")!;
    expect(link.hasAttribute("href")).toBe(false);
    link.click();
    const modal = document.querySelector("dialog[open]")!;
    expect(modal?.querySelector("div")?.textContent).toBe(href);
    expect(modal.querySelector("strong")?.textContent).toContain("vscode:");
    dom.update([[3, "app", "href", "mailto:a@example.test"]]);
    expect(modal.querySelector("a")?.getAttribute("href")).toBe(href);
    modal.querySelector("button")!.click();
    link.click();
    expect(document.querySelector("dialog[open] div")?.textContent).toBe("mailto:a@example.test");
  } finally {
    dom.close();
    root.remove();
  }
});

test("root anchors use the mount without treating IDs as registered shortcuts", () => {
  for (const mount of ["","org/app","library"]) {
    const root = "https://example.test" + (mount ? "/" + mount : "");
    const link = (href:string) => resourceLinkURL(href, root + "/page", mount);
    expect(link("/?q=1#notes")).toBe(root + "/?q=1#notes");
    expect(link("library/book/1")).toBe(root + "/library/book/1");
    expect(link("library?resource=other")).toBeUndefined();
    expect(link("api/forms")).toBeUndefined();
    if (mount === "org/app") expect(link("/library")).toBeUndefined();
  }
});

test("root history can use dependency names and rejects service paths", () => {
  for (const mount of ["","org/app"]) {
    const root = mount ? "/" + mount : "";
    const initial = "https://example.test" + root + "/";
    const target = new EventTarget() as Window;
    const calls: string[] = [];
    installLocation(target, initial, mount, (_from, href) => calls.push(href));
    target.history.pushState(null, "", root + "/library/nested");
    expect(calls).toEqual([initial + "library/nested"]);
    for (const path of ["/api/forms","/graphql","/runtime/config","/assets","/health"]) {
      expect(() => target.history.pushState(null, "", root + path)).toThrow();
      expect(() => target.location.replace(root + path)).toThrow();
    }
    expect(target.location.href).toBe(initial + "library/nested");
  }
});

test("embedded anchors allow only relative links scoped to the current page resource", () => {
  const page = "https://example.test/main/?filter=one";
  const resolve = (href:string) => slotLinkURL(href, page, "main");
  for (const href of ["#two", "?product=1", "items/3", "./items#one", "./library", "library/private"]) {
    expect(resolve(href)).toBe(new URL(href, page).href);
  }
  for (const href of ["", " /main/", "//example.test/main/", page, " JAVASCRIPT:alert(1)",
      "java\nscript:x", "foo\\bar", "mailto:a@b.test", "?resource=library", "../other",
      "gr%61phql", "api/forms", "%2e%2e/other", "x%2fy", "x%255cy"]) {
    expect(resolve(href),href).toBeUndefined();
  }
  expect(slotLinkURL("?id=1", page, undefined)).toBeUndefined();
  expect(slotLinkURL("../ok", "https://example.test/outside/", "main")).toBeUndefined();
});
