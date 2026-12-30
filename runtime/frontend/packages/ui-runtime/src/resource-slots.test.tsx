import { Window } from "happy-dom";
import * as worker from "./resource-worker";
import { ROOT_ID } from "@remote-dom/core";
import React from "react";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { MessageChannel, Worker as NodeWorker } from "node:worker_threads";
import { render, cleanup } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import { bundleWorker } from "../../../apps/web/bundle-worker";
import { GraphqlResourceIdsContext, ResourceRenderer, ResourceScopeContext } from "./index";
import type { CompiledResource } from "@datapath/contracts";

// Exercise the production SES entry and Threads transport in separate isolates.
let entry: string;
const workers = new Set<NodeWorker>();
const started = vi.fn();
beforeAll(async () => { entry = await bundleWorker(); });
beforeEach(() => {
  const browser = new Window({url: "https://example.test/"});
  for (const key of ["window","document","Node","DocumentFragment","Element","HTMLElement","HTMLAnchorElement",
    "HTMLInputElement","MouseEvent","UIEvent","KeyboardEvent","Event","EventTarget"] as const) {
    vi.stubGlobal(key, browser[key]);
  }
  vi.stubGlobal("React", React);
  started.mockClear();
  store = mockStore();
  vi.stubGlobal("Worker", class {
    constructor() {
      const {port1, port2} = new MessageChannel();
      const worker = new NodeWorker(
        '"use strict"; globalThis.self = require("node:worker_threads").workerData; self.start();\n' + entry,
        {eval:true, workerData:port2, transferList:[port2]},
      );
      workers.add(worker);
      started();
      port1.start();
      return Object.assign(port1, {terminate() {
        workers.delete(worker);
        port1.close();
        void worker.terminate();
      }});
    }
  });
  window.history.replaceState(null, "", "/?private=shop");
});
afterEach(() => {
  cleanup();
  for (const worker of workers) void worker.terminate();
  workers.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const example = (id: string): CompiledResource => {
  const shop = new URL("../../../../../examples/shop/app/", import.meta.url);
  const {dependencies} = JSON.parse(readFileSync(new URL("index.json", shop), "utf8"));
  const dir = id === "shop" ? shop : new URL(`../${id}/${dependencies[id]}/`, shop);
  const manifest = JSON.parse(readFileSync(new URL("index.json", dir), "utf8"));
  const file = (path: string) => readFileSync(new URL(path, dir), "utf8");
  return {
    id, queries:{},
    workerFormTypes:manifest.dataTypes?.map((t:{type:string})=>t.type),
    ui:{source:file(manifest.ui.script), styles:file(manifest.ui.styles)},
  };
};

let store: ReturnType<typeof mockStore>;
function mockStore() {
  const items = new Map<string,{product_id:string;product_name:string;quantity:number}>();
  const writes = vi.fn();
  const state = {items, writes, reject:false, readError:false, catalog:async () => {
    const seed = new URL("../../../../../examples/shop/app/dbt/seeds/catalog.csv", import.meta.url);
    const rows = readFileSync(seed, "utf8").trim().split(/\r?\n/).slice(1).map(line => {
      const [order,product_id,product_name,price,shape,color,background,striped,featured] = line.split(",");
      return {sort_order:+order,product_id,product_name,price:+price,shape,color,background,
        striped:+striped,featured:+featured};
    });
    return Response.json({data:{shop__catalog__products:rows.reverse()}});
  }};
  vi.stubGlobal("fetch", async (url:string, init:RequestInit) => {
    const body = JSON.parse(String(init.body));
    if (url === "/api/forms") {
      writes(body);
      if (state.reject || body.type !== "basket_change") return Response.json({}, {status:400});
      const {product_id, product_name, quantity} = body;
      const current = items.get(product_id);
      if (body.operation === "add") {
        items.set(product_id, {product_id,product_name,quantity:(current?.quantity ?? 0)+quantity});
      } else if (body.operation === "remove" || body.operation === "decrease") {
        if (body.operation === "remove" || !current || current.quantity <= 1) items.delete(product_id);
        else current.quantity--;
      } else return Response.json({}, {status:400});
      return Response.json({}, {status:201});
    }
    if (body.query.includes("shop__catalog__products")) return state.catalog();
    if (body.query.includes("basket__current__items") && !state.readError) {
      return Response.json({data:{basket__current__items:[...items.values()]}});
    }
    return Response.json({errors:[{message:"Read failed"}]});
  });
  return state;
}
const action = "product.actions";
const registry = {
  [action]:{hosts:["shop"],providers:["basket"]},
  "header.right":{hosts:["shop"],providers:["basket"]},
  "basket.count":{hosts:["shop"],providers:["basket"]},
  "basket.items":{hosts:["shop"],providers:["basket"]},
};
const script = (id:string, source:string): CompiledResource => ({id, queries:{}, ui:{source}});

function open(page: CompiledResource, peers: CompiledResource[], slotRegistry: Record<string, {hosts:string[];providers:string[]}> = registry, prefix = "") {
  const resources = Object.fromEntries([page,...peers].map(r => [r.id,r]));
  const owners: Record<string,{id:string;scope:string}> = {};
  if (resources.basket) owners.basket__current__ = {id:"basket",scope:"current"};
  if (resources.shop) owners.shop__catalog__ = {id:"shop",scope:"catalog"};
  const view = render(<GraphqlResourceIdsContext.Provider value={owners}>
    <ResourceScopeContext.Provider value={{id:page.id, prefix, slotRegistry, resources}}>
      <ResourceRenderer resource={page}/>
    </ResourceScopeContext.Provider>
  </GraphqlResourceIdsContext.Provider>);
  const root = view.container.querySelector("section")?.shadowRoot!;
  return {root, view};
}
const eventually = (verify: () => void) => vi.waitFor(verify, {timeout:3000, interval:15});
const output = (root: ParentNode, name = action) => {
  const marker = root.querySelector('[data-dp-slot="' + name + '"]');
  return (marker?.querySelector("[data-dp-content]") ?? marker)?.shadowRoot?.querySelector("section")?.shadowRoot;
};
const control = (root: ParentNode, label:string) =>
  [...root.querySelectorAll("button")].find(button => button.textContent === label)!;
const simplePage = () => script("shop", `
  document.body.innerHTML = '<button>Hide actions</button><span data-dp-slot="product.actions"></span>';
  document.querySelector("span").setAttribute("data-dp-context", JSON.stringify({productId:"a"}));
  document.querySelector("button").onclick = () => document.querySelector("span").remove();
`);

test.each(["tasktracker", "personal_budget", "hacker_news", "table_browser"])(
  "%s owns unknown paths under its mount", async id => {
    window.history.replaceState(null, "", "/team/app/missing");
    const file = new URL("../../../../../examples/basic/" + id + "/ui/bundle.js", import.meta.url);
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const {root} = open(script(id, readFileSync(file, "utf8")), [], {}, "team/app");
    await eventually(() => expect(root.querySelector('[role="alert"]')?.textContent).toContain("Route not found: /missing"));
    expect(fetch).not.toHaveBeenCalled();
  },
);

test("shop clicks reach one lazy basket tree, retained across placement removal", async () => {
  const shop = example("shop"), basket = example("basket");
  const {root,view} = open(shop,[basket,script("unused", "throw Error()")],{
    ...registry, unused:{hosts:["shop"],providers:["unused"]},
  });
  await eventually(() => expect(output(root)?.querySelector("button")?.textContent).toContain("Add to basket"));
  expect(started).toHaveBeenCalledTimes(2);
  expect(root.querySelector("style")!.textContent).toBe(shop.ui!.styles);
  expect(output(root)!.querySelector("style")!.textContent).toBe(basket.ui!.styles);
  const first = output(root)!.querySelector("button")!;
  first.click();
  await eventually(() => expect(output(root)?.textContent).toContain("In basket: 1"));
  expect(root.textContent).not.toContain("Your basket");
  const toggle = control(root,"Hide actions");
  toggle.click();
  await eventually(() => expect(output(root)).toBeFalsy());
  expect(workers.size).toBe(2);
  first.click();
  toggle.click();
  await eventually(() => expect(output(root)?.textContent).toContain("In basket: 1"));
  expect(output(root)!.querySelector("button")).not.toBe(first);
  expect(started).toHaveBeenCalledTimes(2);
  view.unmount();
  expect(workers.size).toBe(0);
});

test("opens only the standalone basket page when there is no placement", async () => {
  const {root} = open(example("basket"), []);
  await eventually(() => expect(root.textContent).toContain("Your basket is empty"));
  expect(store.writes).not.toHaveBeenCalled();
  expect(root.querySelector("button")).toBeNull();
  expect(started).toHaveBeenCalledOnce();
});

test("the basket keeps confirmed units and retries reads without replaying additions", async () => {
  const page = open(simplePage(),[example("basket")]);
  const branch = () => output(page.root)!;
  await eventually(()=>expect(branch()?.textContent).toContain("In basket: 0"));
  expect(store.writes).not.toHaveBeenCalled();
  store.reject = true;
  control(branch(),"Add to basket").click();
  await eventually(()=>expect(branch().textContent).toContain("Could not update"));
  expect(branch().textContent).toContain("In basket: 0");
  store.reject = false;
  store.readError = true;
  control(branch(),"Add to basket").click();
  await eventually(()=>expect(control(branch(),"Reload basket")).toBeTruthy());
  expect(branch().textContent).toContain("In basket: 0");
  store.readError = false;
  control(branch(),"Reload basket").click();
  await eventually(()=>expect(branch().textContent).toContain("In basket: 1"));
  expect(store.writes).toHaveBeenCalledTimes(2);
  page.view.unmount();
  const direct = open(example("basket"),[]);
  await eventually(()=>expect(direct.root.querySelector("li")?.textContent).toContain("a"));
  expect(direct.root.textContent).toContain("In basket: 1");
  expect(direct.root.querySelector("li a")).toBeNull();
  direct.view.unmount();
  window.history.replaceState(null,"","/basket");
  const missing = open(example("shop"), [example("basket")]);
  await eventually(()=>expect(output(missing.root,"basket.items")?.querySelector("li")?.textContent).toContain("Qty 1"));
  expect(output(missing.root,"basket.items")?.querySelector("a")).toBeNull();
  expect(store.writes).toHaveBeenCalledTimes(2);
});

test("a queued addition stays visible after the first click fails and the card disappears", async () => {
  const request = fetch;
  let release!: () => void;
  const waiting = new Promise<void>(resolve => { release = resolve; });
  let posts = 0;
  vi.stubGlobal("fetch", async (url:string, init:RequestInit) => {
    if (url === "/api/forms") {
      if (++posts === 1) return Response.json({}, {status:400});
      await waiting;
    }
    return request(url, init);
  });
  const {root} = open(example("shop"), [example("basket")]);
  await eventually(()=>expect(output(root)?.textContent).toContain("In basket: 0"));
  const button = control(output(root)!, "Add to basket");
  button.click();
  button.click();
  await eventually(()=>expect(posts).toBe(2));
  control(root,"Hide actions").click();
  await eventually(()=>expect(output(root)).toBeFalsy());
  const status = () => output(root, "header.right")?.textContent;
  try {
    await eventually(()=>expect(status()).toContain("Updating…"));
    expect(status()).toContain("Could not update");
    expect(output(root,"basket.count")?.querySelector("a")).toBeFalsy();
  } finally {
    release();
  }
  await eventually(()=>expect(output(root,"basket.count")?.textContent).toContain("Basket: 1"));
  expect(status()).not.toContain("Updating…");
  expect(status()).toContain("Could not update");
  expect(store.writes).toHaveBeenCalledOnce();
});

function shopRegistry(providers:string[]) {
  return Object.fromEntries(Object.keys(registry).map(name=>[name, {hosts:["shop"], providers}]));
}

test("the shop reads the catalog on mount and retries without a local fallback or writes", async () => {
  let release!: (response:Response) => void;
  store.catalog = () => new Promise(resolve => { release = resolve; });
  const {root,view} = open(example("shop"), [], shopRegistry([]));
  await eventually(()=>expect(root.textContent).toContain("Loading catalog"));
  await eventually(()=>expect(release).toBeTypeOf("function"));
  release(Response.json({errors:[{message:"Unavailable"}]}));
  await eventually(()=>expect(root.textContent).toContain("Catalog unavailable"));
  expect(root.querySelector("article")).toBeNull();
  const product = {product_id:"custom",product_name:"New bowl",price:49,sort_order:1,
    shape:"bowl",color:"#010203",background:"#fefefe",striped:0,featured:1};
  store.catalog = async () => Response.json({data:{shop__catalog__products:[product]}});
  control(root,"Reload catalog").click();
  await eventually(()=>expect(root.querySelector("article h2")?.textContent).toBe("New bowl"));
  expect(root.querySelector("article")?.textContent).toContain("$49");
  expect(root.querySelector("article")?.textContent).toContain("Solid glaze");
  expect(root.querySelectorAll("article")).toHaveLength(1);
  view.unmount();
  store.catalog = async () => Response.json({data:{shop__catalog__products:[]}});
  const empty = open(example("shop"), [], shopRegistry([]));
  await eventually(()=>expect(empty.root.textContent).toContain("No products available"));
  expect(store.writes).not.toHaveBeenCalled();
});

test("a failed product read keeps a return link without providers", async () => {
  window.history.replaceState(null,"","/shop/product/Tide-mug-stripe");
  store.catalog = async () => Response.json({}, {status:503});
  const {root} = open(example("shop"), [], shopRegistry([]), "shop");
  await eventually(()=>expect(root.textContent).toContain("Catalog unavailable"));
  expect(root.querySelector("a")?.href).toBe("https://example.test/shop/");
  expect(store.writes).not.toHaveBeenCalled();
});

test("saved basket lines survive a failed catalog read and regain links on retry", async () => {
  window.history.replaceState(null,"","/basket");
  store.items.set("Tide-mug-stripe",{product_id:"Tide-mug-stripe",product_name:"Tide mug",quantity:2});
  const read = store.catalog;
  store.catalog = async () => Response.json({}, {status:503});
  const {root} = open(example("shop"), [example("basket")]);
  const list = () => output(root, "basket.items");
  await eventually(()=>expect(root.textContent).toContain("Catalog unavailable"));
  await eventually(()=>expect(list()?.textContent).toContain("Qty 2"));
  expect(list()?.querySelector("li a")).toBeNull();
  store.catalog = read;
  control(root,"Reload catalog").click();
  await eventually(()=>expect(list()?.querySelector("li a")?.textContent).toBe("Tide mug"));
  expect(store.writes).not.toHaveBeenCalled();
});

test.each(["", "shop", "team/store", "org/product"])("catalog, both counters and basket link to shop pages under /%s", async prefix => {
  const base = prefix ? "/" + prefix + "/" : "/";
  window.history.replaceState(null,"",base);
  const shop = () => open(example("shop"), [example("basket")], registry, prefix);
  const page = shop();
  const links = () => ["header", "footer"].map(tag =>
    output(page.root.querySelector(tag)!, "basket.count")?.querySelector("a"));
  const checkLinks = (n:number) => eventually(() => {
    expect(links()).toHaveLength(2);
    for (const link of links()) {
      expect(link?.href).toBe(window.location.origin + base + "basket");
      expect(link?.getAttribute("aria-label")).toBe("Basket: "+n);
      expect(link?.querySelector("strong")?.textContent).toBe("Basket: "+n);
      expect(link?.querySelector("button")).toBeNull();
    }
  });
  await checkLinks(0);
  const card = page.root.querySelector("article")!;
  const target = window.location.origin + base + "product/Tide-mug-stripe";
  expect(card.querySelector("svg")?.closest("a")?.href).toBe(target);
  expect(card.querySelector("h2")?.closest("a")?.href).toBe(target);
  expect(card.querySelector("[data-dp-slot]")?.closest("a")).toBeNull();
  await eventually(()=>expect(output(page.root)?.querySelector("button")).toBeTruthy());
  output(page.root)!.querySelector("button")!.click();
  await checkLinks(1);
  const destination = links()[1]!.href;
  page.view.unmount();
  window.history.replaceState(null,"",destination);
  const {root,view} = shop();
  await eventually(()=>expect(root.querySelector("h1")?.textContent).toBe("Your basket"));
  expect(root.querySelector("article")).toBeNull();
  expect(root.querySelector("a")?.href).toBe(window.location.origin + base);
  await eventually(()=>expect(output(root,"basket.items")?.textContent).toContain("In basket: 1"));
  await eventually(()=>expect(output(root,"basket.items")?.querySelector("li a")).toBeTruthy());
  const product = output(root,"basket.items")!.querySelector("li a");
  expect(product?.textContent).toBe("Tide mug");
  expect(product?.href).toBe(target);
  view.unmount();
  window.history.replaceState(null,"",product!.href);
  const detail = shop();
  await eventually(()=>expect(detail.root.querySelector("article h2")?.textContent).toBe("Tide mug"));
  expect(detail.root.querySelectorAll("article")).toHaveLength(1);
  expect(detail.root.querySelector("article small")?.textContent).toBe("Hand-striped");
  expect(detail.root.querySelector("a")?.href).toBe(window.location.origin + base);
  for (const tag of ["header","footer"]) {
    await eventually(()=>expect(output(detail.root.querySelector(tag)!, "basket.count")?.querySelector("a")?.href).toBe(destination));
  }
  await eventually(()=>expect(output(detail.root)?.textContent).toContain("In basket: 1"));
  expect(store.writes).toHaveBeenCalledOnce();
},15000);

test("direct product paths work without providers and unknown IDs keep a way back", async () => {
  for (const id of ["Fern-vase-stripe","missing"]) {
    window.history.replaceState(null,"","/org/shop/product/"+id+"?from=catalog#details");
    const {root,view} = open(example("shop"), [], shopRegistry([]), "org/shop");
    await eventually(()=>expect(root.querySelector("h1")).toBeTruthy());
    expect(root.querySelector("a")?.href).toBe("https://example.test/org/shop/");
    expect(root.querySelectorAll("article")).toHaveLength(id === "missing" ? 0 : 1);
    if (id === "missing") expect(root.textContent).toContain("Product unavailable");
    else expect(root.querySelector("h2")?.textContent).toBe("Fern vase");
    view.unmount();
  }
});

test("pending list edits suspend product links until the projection is confirmed", async () => {
  window.history.replaceState(null,"","/basket");
  store.items.set("Fern-vase-stripe",{product_id:"Fern-vase-stripe",product_name:"Fern vase",quantity:1});
  const request = fetch;
  let release!: () => void;
  const waiting = new Promise<void>(resolve => { release = resolve; });
  vi.stubGlobal("fetch", async (url:string, init:RequestInit) => {
    if (url === "/api/forms") await waiting;
    return request(url, init);
  });
  const {root} = open(example("shop"), [example("basket")]);
  const list = () => output(root,"basket.items")!;
  await eventually(()=>expect(list()?.querySelector("li a")).toBeTruthy());
  control(list(),"+").click();
  try {
    await eventually(()=>expect(list().textContent).toContain("Updating…"));
    expect(list().querySelector("li a")).toBeNull();
  } finally { release(); }
  await eventually(()=>expect(list().querySelector("li a")).toBeTruthy());
  expect(list().textContent).toContain("Qty 2");
});

test("list edits change only the selected variant and persist through standalone and empty states", async () => {
  window.history.replaceState(null,"","/basket");
  for (const id of ["Tide-mug-stripe","Tide-mug-plain"]) {
    store.items.set(id,{product_id:id,product_name:"Tide mug",quantity:2});
  }
  const page = open(example("shop"), [example("basket")]);
  const list = () => output(page.root,"basket.items")!;
  const line = () => list().querySelector("li")!;
  await eventually(()=>expect(list()?.querySelectorAll("li")).toHaveLength(2));
  for (const button of line().querySelectorAll("button")) {
    expect(button.getAttribute("aria-label")).toContain("Tide-mug-stripe");
  }
  expect(store.writes).not.toHaveBeenCalled();
  control(line(),"+").click();
  await eventually(()=>expect(line().querySelector("strong")?.textContent).toBe("Qty 3"));
  expect(list().textContent).toContain("In basket: 5");
  control(line(),"−").click();
  await eventually(()=>expect(line().querySelector("strong")?.textContent).toBe("Qty 2"));
  expect(store.writes).toHaveBeenLastCalledWith({type:"basket_change",product_id:"Tide-mug-stripe",operation:"decrease"});
  store.reject = true;
  control(line(),"Remove").click();
  await eventually(()=>expect(list().querySelector('[role="alert"]')?.textContent).toContain("Could not"));
  expect(list().querySelectorAll("li")).toHaveLength(2);
  store.reject = false;
  store.readError = true;
  control(line(),"Remove").click();
  await eventually(()=>expect(control(list(),"Reload basket")).toBeTruthy());
  expect(list().querySelectorAll("li")).toHaveLength(2);
  store.readError = false;
  control(list(),"Reload basket").click();
  await eventually(()=>expect(list().querySelectorAll("li")).toHaveLength(1));
  expect(line().textContent).toContain("Tide-mug-plain");
  expect(list().textContent).toContain("In basket: 2");
  expect(store.writes).toHaveBeenCalledTimes(4);
  page.view.unmount();
  const standalone = open(example("basket"),[]);
  await eventually(()=>expect(standalone.root.querySelector("li")?.textContent).toContain("Qty 2"));
  control(standalone.root,"Remove").click();
  await eventually(()=>expect(standalone.root.textContent).toContain("Your basket is empty"));
  standalone.view.unmount();
  const reload = open(example("shop"),[example("basket")]);
  await eventually(()=>expect(output(reload.root,"basket.items")?.textContent).toContain("Your basket is empty"));
  expect(output(reload.root,"basket.items")?.querySelector("li")).toBeNull();
  expect(store.writes).toHaveBeenCalledTimes(5);
},15000);

test("empty, failed and missing basket lists stay distinct and never write on mount", async () => {
  window.history.replaceState(null,"","/basket");
  const absent = open(example("shop"),[],shopRegistry([]));
  await eventually(()=>expect(absent.root.textContent).toContain("Basket unavailable"));
  absent.view.unmount();
  store.readError = true;
  const {root} = open(example("shop"),[example("basket")]);
  const list = () => output(root, "basket.items");
  await eventually(()=>expect(list()?.textContent).toContain("Basket unavailable"));
  expect(list()?.textContent).not.toContain("Your basket is empty");
  store.readError = false;
  control(list()!,"Reload basket").click();
  await eventually(()=>expect(list()?.textContent).toContain("Your basket is empty"));
  expect(store.writes).not.toHaveBeenCalled();
});

test("a substitute provider can fill the basket page without hijacking other actions", async () => {
  const peer = reactResource("other", `
    function Count(){return <a href={useSlotContext().href}>Bag (2)</a>}
    function App() {return <>
      <SlotProxy name="header.right"><button>Help</button></SlotProxy>
      <SlotProxy name="basket.count"><Count/></SlotProxy>
      <SlotProxy name="basket.items"><p>Two books</p></SlotProxy>
    </>}
  `);
  const show = () => open(example("shop"),[peer],shopRegistry(["other"]));
  const page = show();
  await eventually(()=>expect(output(page.root,"header.right")?.textContent).toContain("Help"));
  await eventually(()=>expect(output(page.root,"basket.count")?.textContent).toContain("Bag (2)"));
  const link = output(page.root,"basket.count")!.querySelector("a")!;
  expect(link.href).toBe(window.location.origin + "/basket");
  expect(page.root.querySelector('[data-dp-slot="header.right"]')?.closest("a")).toBeNull();
  window.history.replaceState(null,"",link.href);
  page.view.unmount();
  const list = show();
  await eventually(()=>expect(output(list.root,"basket.items")?.textContent).toContain("Two books"));
  expect(store.writes).not.toHaveBeenCalled();
});

test("slot anchors resolve at the page and lose unsafe destinations on update", async () => {
  window.history.replaceState(null,"","/demo/?private=shop");
  const peer = reactResource("peer", `
    function App() {
      const [unsafe, set] = useState(false);
      return <SlotProxy name="product.actions">
        <a href={unsafe ? "https://outside.test" : "product/12"}>Item</a>
        <a href="peer">Dependency</a>
        <a href="//outside.test">Other</a>
        <button onClick={()=>set(true)}>Change</button>
      </SlotProxy>
    }
  `);
  const {root} = open(simplePage(),[peer],shopRegistry(["peer"]),"demo");
  const links = () => [...output(root)!.querySelectorAll("a")];
  await eventually(()=>expect(links()[0]?.href).toBe("https://example.test/demo/product/12"));
  expect(links()[1]?.href).toBe("https://example.test/demo/peer");
  expect(links()[2]?.hasAttribute("href")).toBe(false);
  control(output(root)!,"Change").click();
  await eventually(()=>expect(links()[0]?.hasAttribute("href")).toBe(false));
  expect(output(root)!.querySelector("[data-external]")).toBeNull();
});

test("the shop handles encoded paths and trailing slashes within its mount", async () => {
  for (const [path, title] of [["%62asket", "Your basket"], ["%70roduct/%46ern-vase-stripe", "Fern vase"],
    ["basket/", "Your basket"], ["product/Fern-vase-stripe/", "Fern vase"]] as const) {
    window.history.replaceState(null,"","/demo/"+path);
    const {root,view} = open(example("shop"), [], shopRegistry([]), "demo");
    await eventually(()=>expect(root.querySelector("h1, h2")).toBeTruthy());
    expect(root.querySelector("article h2")?.textContent ?? root.querySelector("h1")?.textContent).toBe(title);
    expect(root.querySelector("a")?.href).toBe("https://example.test/demo/");
    view.unmount();
  }
});

test("only the shop renders its not-found page for a path named after a dependency", async () => {
  const read = vi.spyOn(store,"catalog");
  window.history.replaceState(null,"","/shop/offers?view=basket");
  const {root} = open(example("shop"), [example("offers")], shopRegistry(["offers"]), "shop");
  await eventually(()=>expect(root.textContent).toContain("Route not found: /offers"));
  expect(read).not.toHaveBeenCalled();
  expect(started).toHaveBeenCalledOnce();
  expect(store.writes).not.toHaveBeenCalled();
});

test("an empty extension point works without a binding or a provider", async () => {
  const {root} = open(example("shop"), [], shopRegistry([]));
  await eventually(() => expect(root.querySelector("[data-dp-slot]")).toBeTruthy());
  expect(output(root)).toBeFalsy();
  expect(root.querySelector("article aside")).toBeNull();
  for (const tag of ["header","footer"]) {
    expect(output(root.querySelector(tag)!, "basket.count")).toBeFalsy();
  }
  expect(started).toHaveBeenCalledOnce();
});

test("rejects undeclared roles and recursive branches while keeping other content", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const shop = script("shop", `
    document.body.innerHTML = '<p>Shop</p><span data-dp-slot="constructor"></span>' +
      '<span data-dp-slot="self"></span><span data-dp-slot="product.actions"></span>';
    document.body.addEventListener("click", () => document.querySelector("p").textContent="leaked");
  `);
  const peer = script("peer", `
    if ("resourcePath" in window || typeof location !== "undefined" || window.location.search || window.workerQueryFields.length)
      throw Error("leaked page state");
    document.body.innerHTML = '<span data-dp-proxy="fake"></span><span data-dp-proxy="product.actions"></span>';
    const slots = window.resourceSlots;
    slots.subscribe(() => {
      for (const {id} of slots.snapshot()) {
        const node = document.createElement("span");
        node.innerHTML = '<button>Alternate</button><span data-dp-slot="back"></span><script></script>';
        node.querySelector("button").onclick = e => e.target.textContent = "Clicked";
        document.querySelector('[data-dp-proxy="product.actions"]').append(node);
        slots.attach(id, node);
      }
    });
  `);
  const {root} = open(shop,[peer],{
    self:{hosts:["shop"],providers:["shop"]}, back:{hosts:["peer"],providers:["shop"]},
    [action]:{hosts:["shop"],providers:["peer"]},
  });
  const button = () => root.querySelector('[data-dp-slot="product.actions"]')?.shadowRoot
    ?.querySelector("section")?.shadowRoot?.querySelector("button");
  await eventually(() => expect(button()?.textContent).toBe("Alternate"));
  button()!.click();
  await eventually(() => expect(button()?.textContent).toBe("Clicked"));
  expect(root.querySelector("p")!.textContent).toBe("Shop");
  expect(started).toHaveBeenCalledTimes(2);
  const diagnostics = warn.mock.calls.flat().join(" ");
  for (const name of ["constructor","fake","self","back"]) expect(diagnostics).toContain(name);
});

test("a failed provider is local to the slot and cannot use the page grants", async () => {
  const network = vi.fn();
  vi.stubGlobal("fetch", network);
  const shop = {...simplePage(), workerFormTypes:["shop_write"], workerQueryFields:["shop__db__items"]};
  const basket = script("basket", `
    Promise.all([
      fetch("/api/forms", {method:"POST",body:'{"type":"shop_write"}'}),
      fetch("/graphql", {method:"POST",body:'{"query":"{shop__catalog__products{product_id}}"}'}),
      fetch("/graphql", {method:"POST",body:'{"query":"{shop__db__items{id}}"}'})
    ]).then(responses => {
      if (responses.every(r => r.status === 403)) {
        const el = document.createElement("span");
        el.setAttribute("data-dp-proxy","denied");
        document.body.append(el);
      }
    });
  `);
  const warn = vi.spyOn(console,"warn").mockImplementation(() => {});
  const broken = script("broken", 'throw Error("broken")');
  const working = reactResource("alternative", `
    function App() {
      const [n,set] = useState(0);
      return <SlotProxy name="product.actions"><button onClick={()=>set(n+1)}>In basket: {n}</button></SlotProxy>
    }
  `);
  const {root} = open(shop,[basket,broken,working],{[action]:{hosts:["shop"],providers:["basket","broken","alternative"]}});
  await eventually(() => expect(warn.mock.calls.flat().join(" ")).toContain("denied"));
  expect(network).not.toHaveBeenCalled();
  await eventually(() => expect(output(root)?.querySelector("button")).toBeTruthy());
  await eventually(() => expect(workers.size).toBe(3));
  expect(started).toHaveBeenCalledTimes(4);
  output(root)!.querySelector("button")!.click();
  await eventually(() => expect(output(root)?.textContent).toContain("In basket: 1"));
  root.querySelector("button")!.click();
  await eventually(() => expect(root.querySelector("[data-dp-slot]")).toBeNull());
});

test("no provider starts until a placement appears, and its standalone page never mounts", async () => {
  const page = script("shop", `
    document.body.innerHTML = '<button>Show</button>';
    document.querySelector("button").onclick = () => {
      const slot = document.createElement("span");
      slot.setAttribute("data-dp-slot", "product.actions");
      slot.setAttribute("data-dp-context", JSON.stringify({productId:"a"}));
      document.body.append(slot);
    };
  `);
  const basket = example("basket");
  // Detect even an invisible page in the provider's virtual DOM.
  basket.ui!.source = `
    new MutationObserver(() => {
      if (document.querySelector("main")) document.body.replaceChildren();
    }).observe(document.body,{childList:true,subtree:true});
  ` + basket.ui!.source;
  const {root} = open(page, [basket]);
  await eventually(() => expect(root.querySelector("button")).toBeTruthy());
  expect(started).toHaveBeenCalledOnce();
  root.querySelector("button")!.click();
  await eventually(() => expect(output(root)?.querySelector("button")).toBeTruthy());
  expect(started).toHaveBeenCalledTimes(2);
  output(root)!.querySelector("button")!.click();
  await eventually(() => expect(output(root)?.textContent).toContain("In basket: 1"));
});

test("a rejected duplicate proxy cannot claim the registered proxy's output", async () => {
  const warn = vi.spyOn(console,"warn").mockImplementation(() => {});
  const peer = script("basket", `
    document.body.innerHTML = '<span data-dp-proxy="product.actions"></span>'.repeat(2);
    const slots = window.resourceSlots;
    slots.subscribe(() => {
      for (const {id} of slots.snapshot()) {
        for (const proxy of [...document.querySelectorAll("span")].reverse()) {
          const output = document.createElement("span");
          output.innerHTML = proxy === document.body.firstChild ? "<button>Correct</button>" : "<button>Wrong</button>";
          proxy.append(output);
          slots.attach(id, output);
        }
      }
    });
  `);
  const {root} = open(simplePage(), [peer]);
  await eventually(() => expect(output(root)?.querySelector("button")).toBeTruthy());
  expect(output(root)?.querySelector("button")?.textContent).toBe("Correct");
  expect(warn.mock.calls.flat().join(" ")).toContain("duplicate");
});

test("sibling placements share one provider tree and close independently", async () => {
  const page = script("shop", `
    document.body.innerHTML = '<button>Remove first</button>' +
      '<span data-dp-slot="product.actions"></span>'.repeat(2);
    for (const slot of document.querySelectorAll("span")) slot.setAttribute("data-dp-context", JSON.stringify({productId:"a"}));
    document.querySelector("button").onclick = () => document.querySelector("span").remove();
  `);
  const {root} = open(page, [example("basket")]);
  const branches = () => [...root.querySelectorAll("[data-dp-slot]")].map(
    marker => marker.shadowRoot?.querySelector("section")?.shadowRoot,
  );
  await eventually(() => expect(branches().filter(b => b?.querySelector("button"))).toHaveLength(2));
  expect(started).toHaveBeenCalledTimes(2);
  const [first, second] = branches();
  first!.querySelector("button")!.click();
  await eventually(() => expect(second!.querySelector("strong")?.textContent).toBe("In basket: 1"));
  root.querySelector("button")!.click();
  await eventually(() => expect(branches()).toHaveLength(1));
  expect(branches()[0]).toBe(second);
  second!.querySelector("button")!.click();
  await eventually(() => expect(second!.querySelector("strong")?.textContent).toBe("In basket: 2"));
});

function reactResource(id: string, jsx: string) {
  const web = new URL("../../../apps/web/",import.meta.url);
  const {buildSync} = createRequire(new URL("package.json",web))("esbuild");
  const source = `
    import {createRoot} from "react-dom/client";
    import {useState, useEffect} from "react";
    import {Slot, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots";
    ${jsx}
    createRoot(document.body).render(<App/>);
  `;
  return script(id, buildSync({
    stdin:{contents:source,loader:"jsx",resolveDir:fileURLToPath(web)}, write:false,
    bundle:true, jsx:"automatic", minify:true, define:{"process.env.NODE_ENV":'"production"'},
  }).outputFiles[0].text);
}

test("keyed moves keep local state and apply simultaneous shallow context changes per slot", async () => {
  const page = reactResource("shop", `
    function App() {
      const [reverse, toggle] = useState(false);
      return <Slot.ContextProvide value={{currency:"EUR",details:{old:1}, common:[null, true]}}>
        <button onClick={()=>toggle(!reverse)}>Swap</button>
        {(reverse ? ["b","a"] : ["a","b"]).map(productId =>
          <article key={productId}>
            <Slot.ContextProvide value={{productId, details:{new:2}}}>
              <Slot name="product.actions" context={productId === "b" && reverse ?
                {currency:"USD",details:null} : {}}/>
            </Slot.ContextProvide>
          </article>)}
      </Slot.ContextProvide>;
    }
  `);
  const provider = reactResource("basket", `
    function Action(){
      const [clicks, click] = useState(0);
      return <button onClick={()=>click(clicks+1)}>{JSON.stringify({...useSlotContext(),clicks})}</button>;
    }
    function App(){ return <SlotProxy name="product.actions"><Action/></SlotProxy>; }
  `);
  const {root} = open(page, [provider]);
  const button = (i:number) => output(root.querySelectorAll("article")[i]!)?.querySelector("button");
  const data = (i:number) => JSON.parse(button(i)!.textContent!);
  await eventually(() => expect(root.querySelectorAll("article")).toHaveLength(2));
  await eventually(() => expect(button(1)).toBeTruthy());
  const second = button(1)!;
  second.click();
  await eventually(() => expect(data(1)).toEqual({productId:"b",currency:"EUR",details:{new:2},common:[null,true],clicks:1}));
  control(root,"Swap").click();
  await eventually(() => expect(data(0)).toEqual({productId:"b",currency:"USD",details:null,common:[null,true],clicks:1}));
  expect(button(0)).toBe(second);
  expect(data(1)).toMatchObject({productId:"a",currency:"EUR",clicks:0});
  expect(root.querySelector("[data-dp-context]")).toBeNull();
});

test("bad context from the adapter or a raw marker disables only its placement", async () => {
  const warn = vi.spyOn(console,"warn").mockImplementation(() => {});
  const page = reactResource("shop", `
    function Nested() {
      const fields = useSlotContext();
      return <Slot name="product.actions" context={fields}/>;
    }
    function App() {
      return <>
        <Slot.ContextProvide value={{no:undefined}}>
          <Nested/>
        </Slot.ContextProvide>
        <Slot name="product.actions" context={{huge:'"'.repeat(30000)}}/>
        <span data-dp-slot="product.actions" data-dp-context='{"hidden":1e999}'/>
        <span data-dp-slot="product.actions" data-dp-context="[]"/>
        <Slot name="product.actions" context={{productId:"valid"}}/>
      </>;
    }
  `);
  const {root} = open(page,[example("basket")]);
  await eventually(() => expect(root.querySelectorAll("[data-dp-slot]")).toHaveLength(5));
  const sections = [...root.querySelectorAll("[data-dp-slot]")].map(el => el.shadowRoot);
  await eventually(() => expect(sections[4]?.querySelector("section")?.shadowRoot?.querySelector("button")).toBeTruthy());
  for (const invalid of sections.slice(0,4)) expect(invalid?.querySelector("section")).toBeNull();
  expect(warn.mock.calls.flat().join(" ")).toMatch(/invalid slot context/i);
  expect(warn.mock.calls.flat().join(" ")).not.toContain("hidden");
});

test("100 cards reverse and filter to 10 without recycling placement state or listeners", async () => {
  const {root,view} = open(example("shop"), [example("basket")]);
  const cards = () => [...root.querySelectorAll("article")];
  const add = (card:Element) => output(card)?.querySelector("button");
  const quantity = (card:Element) => output(card)?.querySelector('[aria-label="Quantity"]')?.textContent;
  const counters = () => ["header","footer"].map(tag =>
    output(root.querySelector(tag)!, "basket.count")?.querySelector("strong")?.textContent);
  const total = (n:number) => eventually(() => expect(counters()).toEqual(["Basket: "+n,"Basket: "+n]));
  await eventually(() => expect(cards().filter(add)).toHaveLength(100));
  await total(0);
  expect(store.writes).not.toHaveBeenCalled();
  const original = cards();
  const first = original[0]!, removed = original[1]!;
  const old = add(removed)!;
  const outputs = original.map(card => output(card)!);
  const listeners = outputs.map(dom => vi.spyOn(dom.querySelector("div")!, "removeEventListener"));
  for (const card of [first,removed]) {
    output(card)!.querySelector<HTMLButtonElement>('[aria-label="Increase quantity"]')!.click();
  }
  await eventually(() => expect(quantity(removed)).toBe("2"));
  control(root,"Reverse order").click();
  await eventually(() => expect(cards()[0] === original[99]).toBe(true));
  expect(cards().every((card,i) => card === original[99-i] && output(card) === outputs[99-i])).toBe(true);
  expect(quantity(first)).toBe("2");
  old.click();
  await total(2);
  expect(output(removed)!.textContent).toContain("In basket: 2");
  expect(output(first)!.textContent).toContain("In basket: 0");
  control(root,"Featured only").click();
  await eventually(() => expect(cards()).toHaveLength(10));
  expect(cards().every(card => original.includes(card) && output(card) === outputs[original.indexOf(card)])).toBe(true);
  expect(first.isConnected).toBe(true);
  expect(removed.isConnected).toBe(false);
  expect(listeners.filter(spy => spy.mock.calls.some(([event]) => event === "click"))).toHaveLength(90);
  old.click();
  add(first)!.click();
  await total(4);
  control(root,"All pieces").click();
  await eventually(() => expect(cards().filter(add)).toHaveLength(100));
  const returned = cards()[98]!;
  expect(returned.querySelector("h2")?.textContent).toBe(removed.querySelector("h2")?.textContent);
  expect(add(returned) === old).toBe(false);
  expect(quantity(returned)).toBe("1");
  expect(quantity(first)).toBe("2");
  expect(output(returned)!.textContent).toContain("In basket: 2");
  expect(output(first)!.textContent).toContain("In basket: 2");
  await total(4);
  expect(started).toHaveBeenCalledTimes(2);
  add(first)!.click();
  await total(6);
  expect(store.writes).toHaveBeenLastCalledWith({
    type:"basket_change", operation:"add", product_id:"Tide-mug-stripe", product_name:"Tide mug", quantity:2,
  });
  view.unmount();
  const reload = open(example("shop"), [example("basket")]);
  await eventually(()=>expect(output(reload.root)?.textContent).toContain("In basket: 4"));
  for (const tag of ["header","footer"]) {
    await eventually(()=>expect(output(reload.root.querySelector(tag)!, "basket.count")?.textContent).toContain("Basket: 6"));
  }
  reload.view.unmount();
  const direct = open(example("basket"),[]);
  await eventually(()=>expect(direct.root.querySelectorAll("li")).toHaveLength(2));
  expect(direct.root.textContent).toContain("In basket: 6");
  const lines = [...direct.root.querySelectorAll("li")].map(li=>li.textContent);
  expect(lines).toEqual(expect.arrayContaining([expect.stringMatching(/Tide mug.*Tide-mug-stripe.*4/),
    expect.stringMatching(/Ember bowl.*Ember-bowl-stripe.*2/)]));
  expect(store.writes).toHaveBeenCalledTimes(3);
}, 15000);

test("invalid updates release a placement and delayed replies cannot touch its replacement", async () => {
  const starts = vi.spyOn(worker,"startResourceWorker");
  vi.spyOn(console,"warn").mockImplementation(() => {});
  const page = reactResource("shop", `
    function App() {
      const [step, advance] = useState(0);
      const values = [{productId:"first"}, {bad:"x".repeat(110000)}, {productId:"last"}];
      return <>
        <button onClick={()=>advance(step+1)}>Next</button>
        <span data-dp-slot="product.actions" data-dp-context={JSON.stringify(values[step])}/>
      </>;
    }
  `);
  const peer = reactResource("basket", `
    function Action(){return <button>{useSlotContext().productId}</button>}
    function App(){return <SlotProxy name="product.actions"><Action/></SlotProxy>}
  `);
  const {root} = open(page, [peer]);
  await eventually(() => expect(output(root)?.textContent).toBe("first"));
  const receive = starts.mock.calls[1]![1];
  const dispatch = vi.spyOn(starts.mock.results[1]!.value,"dispatch");
  control(root,"Next").click();
  await eventually(() => expect(output(root)).toBeFalsy());
  const removed = dispatch.mock.calls[0]![0];
  expect(removed).toMatchObject({mounted:false});
  control(root,"Next").click();
  await eventually(() => expect(output(root)?.textContent).toBe("last"));
  receive([[1,ROOT_ID,0]], removed.placement.id);
  expect(output(root)?.textContent).toBe("last");
  expect(starts).toHaveBeenCalledTimes(2);
});

function contributions(root: ParentNode) {
  return [...root.querySelectorAll("[data-dp-content]")].flatMap(outlet =>
    [...outlet.shadowRoot!.querySelectorAll("section")].map(section => section.shadowRoot!));
}

function conditional(id: string) {
  return reactResource(id, `
    let mounts = 0;
    function Action() {
      const {first, stage} = useSlotContext();
      const [mount] = useState(()=>++mounts);
      const [value, set] = useState(0);
      if (stage === 3 || (stage !== 1 && stage !== 4 && (first === "${id}") !== (stage === 0))) return null;
      return <button onClick={()=>set(value+1)}>${id}:{mount}:{value}</button>;
    }
    function App(){return <SlotProxy name="product.actions"><Action/></SlotProxy>}
  `);
}

test("Each uses first fill per placement and preserves returning order and live siblings", async () => {
  const page = reactResource("shop", `
    function App() {
      const [stage,set] = useState(0);
      return <>
        <button onClick={()=>set(stage+1)}>Next</button>
        {["z","a"].map(first=><article key={first}>
          <Slot name="product.actions" context={{first,stage}} fallback={<em>Empty</em>}>
            <footer><Slot.Each><div><Slot.Content/></div></Slot.Each></footer>
          </Slot>
        </article>)}
      </>;
    }
  `);
  const {root} = open(page, [conditional("a"),conditional("z")],{[action]:{hosts:["shop"],providers:["a","z"]}});
  const cards = () => [...root.querySelectorAll("article")];
  const labels = () => cards().map(card=>contributions(card).map(branch=>branch.textContent!.split(":")[0]));
  const next = () => control(root,"Next").click();
  await eventually(() => expect(labels()).toEqual([["z"],["a"]]));
  const first = contributions(cards()[0]!)[0]!.querySelector("button")!;
  const original = first.textContent;
  first.click();
  await eventually(() => expect(first.textContent).toMatch(/:1$/));
  next();
  await eventually(() => expect(labels()).toEqual([["z","a"],["a","z"]]));
  expect(cards().map(card=>card.querySelectorAll("footer > div").length)).toEqual([2,2]);
  const second = contributions(cards()[0]!)[1]!;
  const wrapper = cards()[0]!.querySelector("footer")!.lastElementChild;
  next();
  // The host removes wrappers after the provider clears its shadow content.
  await eventually(() => {
    expect(labels()).toEqual([["a"],["z"]]);
    expect(cards().map(card=>card.querySelectorAll("footer > div").length)).toEqual([1,1]);
  });
  expect(cards()[0]!.querySelector("footer")!.firstElementChild === wrapper).toBe(true);
  expect(contributions(cards()[0]!)[0] === second).toBe(true);
  next();
  await eventually(() => expect(root.querySelectorAll("em")).toHaveLength(2));
  expect(root.querySelector("footer")).toBeNull();
  next();
  await eventually(() => expect(labels()).toEqual([["z","a"],["a","z"]]));
  expect(contributions(cards()[0]!)[0]!.textContent).toBe(original!.slice(0,-1)+"1");
  expect(started).toHaveBeenCalledTimes(3);
});

test("Content groups asynchronous output once and hides decoration on null, failure or filtered output", async () => {
  const page = reactResource("shop", `
    function App() {
      const [stage,advance] = useState(0);
      return <>
        <button onClick={()=>advance(stage+1)}>Next</button>
        <Slot name="product.actions" context={{stage}} fallback={<em>Empty</em>}>
          <footer>Options<Slot.Content/></footer>
        </Slot>
      </>;
    }
  `);
  const delayed = reactResource("z", `
    let loads = 0;
    function Part(){
      const [result,set] = useState(null);
      const {stage} = useSlotContext();
      useEffect(()=>{const n=++loads; const t=setTimeout(()=>set(n),100);return ()=>clearTimeout(t)},[]);
      if (stage === 2) return <script>blocked</script>;
      return result ? <button>Loaded {result}</button> : null;
    }
    function App(){return <SlotProxy name="product.actions"><Part/></SlotProxy>}
  `);
  const other = reactResource("a", `
    function Item(){return useSlotContext().stage === 1 ? <b>Peer</b> : null}
    function App(){return <SlotProxy name="product.actions"><Item/></SlotProxy>}
  `);
  const warn = vi.spyOn(console,"warn").mockImplementation(()=>{});
  const {root} = open(page,[script("bad","throw Error()"),delayed,other],{
    [action]:{hosts:["shop"],providers:["bad","a","z"]},
  });
  await eventually(()=>expect(root.querySelector("em")?.textContent).toBe("Empty"));
  expect(root.querySelector("footer")).toBeNull();
  const labels = () => contributions(root).map(branch=>branch.textContent);
  await eventually(()=>expect(labels()).toEqual(["Loaded 1"]));
  control(root,"Next").click();
  await eventually(()=>expect(labels()).toEqual(["Loaded 1","Peer"]));
  expect(root.querySelectorAll("footer > [data-dp-content]")).toHaveLength(1);
  control(root,"Next").click();
  await eventually(()=>expect(root.querySelector("em")?.textContent).toBe("Empty"));
  expect(root.querySelector("footer")).toBeNull();
  expect(warn.mock.calls.flat().join(" ")).toContain("bad");
});

test("a cycle alone cannot decorate a slot, nested output can fill it later", async () => {
  const warn = vi.spyOn(console,"warn").mockImplementation(()=>{});
  const page = reactResource("shop", `
    function App(){
      const [show,set] = useState(false);
      return <>
        <button onClick={()=>set(!show)}>Toggle</button>
        <Slot name="product.actions" context={{show}} fallback={<em>None</em>}>
          <footer><Slot.Content/></footer>
        </Slot>
      </>;
    }
  `);
  const middle = reactResource("middle", `
    function App(){return <SlotProxy name="product.actions"><Slot name="inner"/></SlotProxy>}
  `);
  const leaf = reactResource("leaf", `
    function Part(){return useSlotContext().show ? <button>Leaf</button> : null}
    function App(){return <SlotProxy name="inner"><Part/></SlotProxy>}
  `);
  const {root} = open(page,[middle,leaf],{
    [action]:{hosts:["shop"],providers:["middle"]},
    inner:{hosts:["middle"],providers:["shop","leaf"]},
  });
  await eventually(()=>expect(warn.mock.calls.flat().join(" ")).toContain("shop -> middle -> shop"));
  await eventually(()=>expect(root.querySelector("em")?.textContent).toBe("None"));
  control(root,"Toggle").click();
  await eventually(()=>expect(output(contributions(root)[0]!, "inner")?.textContent).toBe("Leaf"));
  control(root,"Toggle").click();
  await eventually(()=>expect(root.querySelector("footer")).toBeNull());
});

test("the shop wraps each applicable action and removes a dismissed offer independently", async () => {
  const {root} = open(example("shop"), [example("basket"),example("offers")],{
    ...registry,[action]:{hosts:["shop"],providers:["basket","offers"]},
  });
  const cards = () => [...root.querySelectorAll("article")];
  await eventually(()=>expect(root.querySelectorAll("article aside > div")).toHaveLength(110));
  expect(cards()[1]!.querySelectorAll("aside > div")).toHaveLength(1);
  const first = cards()[0]!;
  const offer = contributions(first).find(dom=>dom.textContent!.includes("Free gift wrap"))!;
  const basket = contributions(first).find(dom=>dom.textContent!.includes("Add to basket"))!;
  basket.querySelector("button")!.click();
  await eventually(()=>expect(basket.textContent).toContain("In basket: 1"));
  offer.querySelector("button")!.click();
  await eventually(()=>expect(first.querySelectorAll("aside > div")).toHaveLength(1));
  expect(contributions(first)[0] === basket).toBe(true);
  expect(contributions(cards()[11]!)).toHaveLength(2);
  expect(started).toHaveBeenCalledTimes(3);
},15000);

test("the host distinguishes pending, empty and failed without exposing a provider identity", async () => {
  const starts = vi.spyOn(worker,"startResourceWorker");
  vi.spyOn(console,"warn").mockImplementation(()=>{});
  const page = reactResource("shop", `
    function App(){
      return <><Slot name="pending" fallback="Pending"/><Slot name="empty" fallback="Empty"/>
        <Slot name="failed" fallback="Failed"/><Slot name="none" fallback="Absent"/></>;
    }
  `);
  const peer = reactResource("peer", `function App(){return <SlotProxy name="empty">{null}</SlotProxy>}`);
  const {root} = open(page, [peer,script("broken","throw Error()")],{
    empty:{hosts:["shop"],providers:["peer"]}, pending:{hosts:["shop"],providers:["peer"]},
    failed:{hosts:["shop"],providers:["broken"]}, none:{hosts:["shop"],providers:[]},
  });
  const spy = vi.spyOn(starts.mock.results[0]!.value,"dispatch");
  await eventually(()=>expect(root.textContent).toContain("Absent"));
  await eventually(()=>expect(root.textContent).toContain("Failed"));
  await eventually(()=>expect(root.textContent).toContain("Empty"));
  function histories() {
    const byMarker = new Map<string,string[]>();
    for (const [{slotReport}] of spy.mock.calls) {
      if (!slotReport) continue;
      const {marker, state} = slotReport;
      byMarker.set(marker,[...byMarker.get(marker) ?? [],state]);
    }
    return [...byMarker.values()];
  }
  await eventually(()=>expect(histories()).toEqual([
    ["pending"], ["pending","empty"], ["pending","failed"], ["empty"],
  ]));
  expect(JSON.stringify(spy.mock.calls)).not.toMatch(/peer|broken/);
});

test("bare slots follow fill order even when the first declared provider finishes last", async () => {
  const page = reactResource("shop", `
    function App(){
      const [stage,set] = useState(0);
      return <><button onClick={()=>set(1)}>Fill</button>
        <Slot name="product.actions" context={{first:"z",stage}}/></>;
    }
  `);
  const {root} = open(page,[conditional("a"),conditional("z")],{[action]:{hosts:["shop"],providers:["a","z"]}});
  const labels = () => [...root.querySelector("[data-dp-slot]")!.shadowRoot!.querySelectorAll("section")]
    .map(section=>section.shadowRoot!.textContent?.[0]);
  await eventually(()=>expect(labels()).toEqual(["z"]));
  control(root,"Fill").click();
  await eventually(()=>expect(labels()).toEqual(["z","a"]));
});

test("the conditional example alone hides empty decoration and keeps the slot registered", async () => {
  const {root} = open(example("shop"), [{...example("offers"),id:"other"}],{
    ...shopRegistry([]),
    [action]:{hosts:["shop"],providers:["other"]},
  });
  const actions = () => root.querySelectorAll("article aside");
  await eventually(()=>expect(actions()).toHaveLength(10));
  const card = root.querySelector("article")!;
  const marker = card.querySelector("[data-dp-slot]");
  contributions(card)[0]!.querySelector("button")!.click();
  await eventually(()=>expect(actions()).toHaveLength(9));
  expect(card.querySelector("aside")).toBeNull();
  expect(card.querySelector("[data-dp-slot]") === marker).toBe(true);
  expect(started).toHaveBeenCalledTimes(2);
});

test("a spoofed destination cannot claim another placement or bypass the DOM filter", async () => {
  const page = reactResource("shop", `
    function App() {
      return <>
        <Slot name="product.actions" context={{productId:"first"}}>
          <div><Slot.Content/></div>
        </Slot>
        <Slot name="product.actions" context={{productId:"second"}}>
          <article><span data-dp-content="1"/><script>blocked</script><Slot.Content/></article>
        </Slot>
      </>;
    }
  `);
  const peer = reactResource("peer", `
    function Item(){return <button>{useSlotContext().productId}</button>}
    function App(){return <SlotProxy name="product.actions"><Item/></SlotProxy>}
  `);
  const {root} = open(page, [peer],{[action]:{hosts:["shop"],providers:["peer"]}});
  await eventually(()=>expect(root.querySelectorAll("[data-dp-content]")).toHaveLength(3));
  const [first,spoof,second] = [...root.querySelectorAll("[data-dp-content]")];
  const text = (node: Element) => node.shadowRoot?.querySelector("section")?.shadowRoot?.textContent;
  await eventually(()=>expect([text(first!),text(second!)]).toEqual(["first","second"]));
  expect(spoof!.shadowRoot).toBeNull();
  expect(root.querySelector("script")).toBeNull();
});

test("a proxy can unregister, return to its original position, then fail without displacing its sibling", async () => {
  const starts = vi.spyOn(worker,"startResourceWorker");
  vi.spyOn(console,"warn").mockImplementation(()=>{});
  const page = reactResource("shop", `
    function App(){
      const [stage,set] = useState(0);
      return <>
        <button onClick={()=>set(1)}>Fill</button>
        <header><Slot name="toggle"/></header>
        <Slot name="product.actions" context={{first:"z",stage}}>
          <Slot.Each><div><Slot.Content/></div></Slot.Each>
        </Slot>
      </>;
    }
  `);
  const peer = reactResource("z", `
    function App(){
      const [show,set] = useState(true);
      return <>
        <SlotProxy name="toggle"><button onClick={()=>set(!show)}>Toggle</button></SlotProxy>
        {show && <SlotProxy name="product.actions"><button>z</button></SlotProxy>}
      </>;
    }
  `);
  const {root} = open(page,[peer,conditional("a")],{
    toggle:{hosts:["shop"],providers:["z"]}, [action]:{hosts:["shop"],providers:["a","z"]},
  });
  const labels = () => contributions(root).map(dom => dom.textContent![0]);
  const toggle = () => output(root, "toggle")!.querySelector("button")!.click();
  await eventually(()=>expect(labels()).toEqual(["z"]));
  const old = contributions(root)[0]!;
  control(root,"Fill").click();
  await eventually(()=>expect(labels()).toEqual(["z","a"]));
  const sibling = contributions(root)[1]!;
  toggle();
  await eventually(()=>expect(labels()).toEqual(["a"]));
  expect(old.host.isConnected).toBe(false);
  toggle();
  await eventually(()=>expect(labels()).toEqual(["z","a"]));
  expect(contributions(root)[0] === old).toBe(false);
  const failure = starts.mock.calls.find(([source])=>source === peer.ui!.source)![2];
  failure("Resource worker failed");
  await eventually(()=>expect(labels()).toEqual(["a"]));
  expect(contributions(root)[0] === sibling).toBe(true);
  sibling.querySelector("button")!.click();
  await eventually(()=>expect(sibling.textContent).toMatch(/:1$/));
});
