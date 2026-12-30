// @vitest-environment happy-dom
import {afterEach, test, vi, expect} from "vitest";
import {resolveProjectLocation} from "./resource-selection";
import {watchRuntimeConfiguration} from "./runtime-config";
import {resourceRequest} from "../../../packages/ui-runtime/src/resource-fetch";

afterEach(() => {
  document.querySelector("base")?.remove();
  vi.unstubAllGlobals();
});

test("all host requests use the same mounted base independent of the current route", async () => {
  const base = document.createElement("base");
  base.setAttribute("href", "/org/news/");
  document.head.append(base);
  const api = vi.fn(async (_url: string) => Response.json({}));
  vi.stubGlobal("fetch",api);
  const request = resourceRequest(["news__"], new AbortController().signal, ["article"]);
  await request({url:"/graphql", method:"POST",body:JSON.stringify({query:"{news__items{id}}"})});
  await request({url:"/api/forms", method:"POST",body:JSON.stringify({type:"article"})});
  const stop = watchRuntimeConfiguration(vi.fn(),vi.fn());
  stop();
  expect(api.mock.calls.map(([url]) => url)).toEqual([
    "/org/news/graphql", "/org/news/api/forms", "/org/news/runtime/revision.json",
  ]);
});

test("rejects multi-resource snapshots without application IDs before fetching any package", async () => {
  const api = vi.fn(async (url:string) => Response.json(url.endsWith("revision.json")
    ? {revision:"x",index:"index.json"}
    : {defaultResource:"one", resources:[{id:"one",file:"one.json"},{id:"two",file:"two.json"}]}));
  vi.stubGlobal("fetch",api);
  const error = vi.fn();
  const stop = watchRuntimeConfiguration(vi.fn(),error);
  await vi.waitFor(() => expect(error).toHaveBeenCalledOnce());
  stop();
  expect(api).toHaveBeenCalledTimes(2);
});

const root = {id:"main",prefix:"",isDefault:true,file:"main.json"};
const peer = {id:"library",isDefault:false,file:"library.json"};
const graph = {
  defaultResource:"main", applicationIds:["backend","main","library"],
  resources:[peer,root], graphqlResources:{backend__db__:{id:"backend",scope:"db"}},
};

async function load(index: unknown, dependency: unknown = {id:"library",ui:{source:"run()"}}) {
  const data = vi.fn(), error = vi.fn();
  const api = vi.fn(async (url:string) => {
    if (url.endsWith("revision.json")) return Response.json({revision:"x",index:"index.json"});
    if (url.endsWith("index.json")) return Response.json(index);
    return Response.json(url.endsWith("main.json") ? {id:"main"} : dependency);
  });
  vi.stubGlobal("fetch",api);
  const stop = watchRuntimeConfiguration(data,error);
  try {
    await vi.waitFor(() => expect(data.mock.calls.length + error.mock.calls.length).toBe(1), {interval:1});
  } finally { stop(); }
  return {api,data,error};
}

test("loads the mounted root and all UI dependencies without granting backend access", async () => {
  const base = document.createElement("base");
  base.setAttribute("href", "/org/app/");
  document.head.append(base);
  const {api,data,error} = await load(graph);
  expect(error).not.toHaveBeenCalled();
  const config = data.mock.calls[0]![0];
  expect(config.index.resources).toEqual([peer,{...root,prefix:"org/app"}]);
  expect(config.resources).toEqual({main:{id:"main"}, library:{id:"library",ui:{source:"run()"}}});
  expect(api.mock.calls.map(([url]) => url).sort()).toEqual(
    ["index.json","library.json","main.json","revision.json"].map(file => "/org/app/runtime/" + file));
});

test("ignores an old dependency prefix while keeping its bundle available", async () => {
  const {data,error} = await load({...graph, resources:[{...peer,prefix:peer.id},root]});
  expect(error).not.toHaveBeenCalled();
  const config = data.mock.calls[0]![0];
  expect(config.index.resources).toEqual([peer,root]);
  expect(config.resources.library.ui.source).toBe("run()");
  expect(resolveProjectLocation(new URL("https://example.test/library"), config.index))
    .toEqual({entry:root,internalPath:"/library"});
});

test("rejects foreign owners, noncanonical prefixes and inconsistent graph membership before fetching packages", async () => {
  for (const index of [
    {...graph,graphqlResources:{"":{id:"main",scope:"db"}}},
    {...graph,graphqlResources:{backend__db__:{id:"main",scope:"other"}}},
    {...graph,applicationIds:["main","library"]},
    {...graph,applicationIds:["backend","main"]},
    {...graph,applicationIds:["backend","main","library","library"]},
    {...graph,resources:[root,peer,peer]},
    {...graph,resources:[peer]},
    {...graph,resources:[root,{...peer,isDefault:true}]},
    {...graph,resources:[{...root,prefix:"main"},peer]},
    {...graph,resources:[root,{...peer,prefix:"other"}]},
    {...graph,resources:[root,{...peer,id:"assets",prefix:"assets"}],applicationIds:["main","backend","assets"]},
    {defaultResource:"main",resources:[{...root,prefix:"legacy"}]},
  ]) {
    const {api,data,error} = await load(index);
    expect(error, JSON.stringify(index)).toHaveBeenCalledOnce();
    expect(data).not.toHaveBeenCalled();
    expect(api).toHaveBeenCalledTimes(2);
  }
});

test("does not publish partial generations or accept a foreign package or query grant", async () => {
  for (const resource of [{id:"other",ui:{source:"x"}}, {id:"library"}, {id:"library",ui:{source:"x"},workerQueryFields:["backend__db__secret"]}]) {
    const {api,data,error} = await load(graph,resource);
    expect(api.mock.calls.some(([url]) => url.endsWith("library.json"))).toBe(true);
    expect(error).toHaveBeenCalledOnce();
    expect(data).not.toHaveBeenCalled();
  }
});

test("publishes slot membership only for UI resources in the active generation", async () => {
  const slotRegistry = {["__proto__"]:{hosts:["library"],providers:["library"]}};
  const {data,error} = await load({...graph,slotRegistry});
  expect(error).not.toHaveBeenCalled();
  expect(data.mock.calls[0]![0].index.slotRegistry).toEqual(slotRegistry);
  for (const invalid of [
    null, [], {" ":{hosts:["library"],providers:[]}}, {x:{hosts:["library"],providers:"library"}},
    {x:{hosts:["library","library"],providers:[]}}, {x:{hosts:["backend"],providers:[]}},
    {x:{hosts:["library"],providers:["foreign"]}}, {x:{hosts:[],providers:["main"]}},
  ]) {
    const result = await load({...graph,slotRegistry:invalid});
    expect(result.error, JSON.stringify(invalid)).toHaveBeenCalledOnce();
    expect(result.data).not.toHaveBeenCalled();
  }
});
