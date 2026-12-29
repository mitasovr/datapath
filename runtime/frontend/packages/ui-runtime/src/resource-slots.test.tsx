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
import { ResourceRenderer, ResourceScopeContext } from "./index";
import { createBrowserRouterAdapter } from "./router";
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
  const dir = new URL("../../../../../examples/slots/.datapath/resources/" + id + "/", import.meta.url);
  const manifest = JSON.parse(readFileSync(new URL("index.json", dir), "utf8"));
  const file = (path: string) => readFileSync(new URL(path, dir), "utf8");
  return {id, queries:{}, ui:{source:file(manifest.ui.script), styles:file(manifest.ui.styles)}};
};
const action = "product.actions";
const registry = {
  [action]:{hosts:["shop"],providers:["basket"]},
  "header.right":{hosts:["shop"],providers:["basket"]},
};
const script = (id:string, source:string): CompiledResource => ({id, queries:{}, ui:{source}});

function open(page: CompiledResource, peers: CompiledResource[], slotRegistry: Record<string, {hosts:string[];providers:string[]}> = registry) {
  const resources = Object.fromEntries([page,...peers].map(r => [r.id,r]));
  const view = render(<ResourceScopeContext.Provider value={{id:page.id, prefix:"", slotRegistry, resources}}>
    <ResourceRenderer resource={page} router={createBrowserRouterAdapter(window)}/>
  </ResourceScopeContext.Provider>);
  const root = view.container.querySelector("section")!.shadowRoot!;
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
  await eventually(() => expect(root.textContent).toContain("Your basket"));
  expect(root.querySelector("button")).toBeNull();
  expect(started).toHaveBeenCalledOnce();
});

test("an empty extension point works without a binding or a provider", async () => {
  const {root} = open(example("shop"), [], {[action]:{hosts:["shop"],providers:[]}, "header.right":{hosts:["shop"],providers:[]}});
  await eventually(() => expect(root.querySelector("[data-dp-slot]")).toBeTruthy());
  expect(output(root)).toBeFalsy();
  expect(root.querySelector("article aside")).toBeNull();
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
    if (typeof location !== "undefined" || window.location.search || window.workerQueryFields.length)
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
  const working = {...example("basket"), id:"alternative"};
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
  const {root} = open(example("shop"), [example("basket")]);
  const cards = () => [...root.querySelectorAll("article")];
  const add = (card:Element) => output(card)?.querySelector("button");
  const quantity = (card:Element) => output(card)?.querySelector('[aria-label="Quantity"]')?.textContent;
  const counters = () => ["header","footer"].map(tag =>
    output(root.querySelector(tag)!, "header.right")?.querySelector("strong")?.textContent);
  const total = (n:number) => eventually(() => expect(counters()).toEqual(["Basket: "+n,"Basket: "+n]));
  await eventually(() => expect(cards().filter(add)).toHaveLength(100));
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
  await eventually(() => expect(labels()).toEqual([["a"],["z"]]));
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
    [action]:{hosts:["shop"],providers:["other"]},
    "header.right":{hosts:["shop"],providers:[]},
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
