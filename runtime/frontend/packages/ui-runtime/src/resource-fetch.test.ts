import { getIntrospectionQuery } from "graphql";
import { expect, it, vi } from "vitest";
import { resourceRequest, workerFetch } from "./resource-fetch";

const own = "demo__pricing__rates";
const request = (query: string) => ({ url: "/graphql", method: "POST", body: JSON.stringify({query}) });

it("returns HTTP failures without calling the network", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error());
  try {
    const send = resourceRequest(["demo__pricing__"], new AbortController().signal);
    for (const query of [
      "{ demo__pricing__rates: other { price } }",
      "{ ...F } fragment F on Query { other { price } }",
      "{ ...F } fragment F on Query { ...F }",
      "{ ... on Query { other { price } } }",
      `mutation { ${own} { price } }`,
      `subscription { ${own} { price } }`,
      `query A { ${own} { price } } query B { other { secret } }`,
    ]) expect((await send(request(query))).status).toBe(403);
    expect((await send(request("{"))).status).toBe(400);
    expect((await send({...request("{}"), url:"https://other"})).status).toBe(403);
    for (const action of ["list", "preview", "test", "activate", "cancel", "revoke"]) {
      expect((await send({url: "/api/rest-connections", method:"POST",
        body: JSON.stringify({resource: "demo", action})})).status).toBe(403);
    }
    expect((await send({...request("{}"), method:"GET"})).status).toBe(405);
    expect(network).not.toHaveBeenCalled();
  } finally { network.mockRestore(); }
});

it("allows role-visible schema metadata even without a subgraph or grants", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockImplementation(async () => Response.json({data: {}}));
  try {
    const send = resourceRequest([], new AbortController().signal);
    const fetch = workerFetch(send);
    const body = JSON.stringify({
      query: "query Inspect($name: String!) { info: __type(name: $name) { fields { name } } }",
      variables: {name: "Query"},
    });
    expect((await fetch("/graphql", {method:"POST", body})).status).toBe(200);
    expect(network).toHaveBeenCalledWith("/graphql", expect.objectContaining({body}));
    expect((await send(request("{ ...F } fragment F on Query { __schema { types { name } } }"))).status).toBe(200);
    expect((await send(request(getIntrospectionQuery()))).status).toBe(200);
    expect(network).toHaveBeenCalledTimes(3);
  } finally { network.mockRestore(); }
});

it("checks each data field independently of introspection", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockResolvedValue(Response.json({}));
  try {
    const send = resourceRequest(["demo__pricing__"], new AbortController().signal, [], ["other__db__items"]);
    const schema = "__schema { queryType { name } }";
    for (const query of [
      `{ ${schema} secret { value } }`,
      "{ __type: secret { value } }",
      `{ ${schema} ...F } fragment F on Query { __schema: secret { value } }`,
      `query A { ${schema} } query B { secret { value } }`,
      `mutation { ${schema} }`,
      "{ __schema_extra { name } }", "{ __typeMore { name } }", "{ __typename }",
    ]) expect((await send(request(query))).status).toBe(403);
    expect(network).not.toHaveBeenCalled();
    expect((await send(request(`{ ${schema} ${own} { price } other__db__items { name } }`))).status).toBe(200);
  } finally { network.mockRestore(); }
});

it("transports variables and HTTP responses but ignores untrusted headers", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response('{"errors":[]}', {status:429}));
  try {
    const fetch = workerFetch(resourceRequest(["demo__pricing__"], new AbortController().signal));
    const body = JSON.stringify({ query: `query Rates($n:Int!){ ...F } fragment F on Query { rates:${own}(limit:$n, where:{price:{_gt:0}}, order_by:[{price:asc}]){price plan { label }} }`, variables:{n:2} });
    const result = await fetch("/graphql", {method:"POST", credentials:"include", headers:{"x-hasura-role":"admin", Authorization:"Bearer untrusted"}, body});
    expect(result.status).toBe(429);
    const multi = `query A { ${own} { price } } query B { ${own} { label } }`;
    expect((await fetch("/graphql", {method:"POST",
      body: JSON.stringify({query:multi, operationName:"B"})})).status).toBe(429);
    expect(await result.json()).toEqual({errors:[]});
    expect(network).toHaveBeenCalledWith("/graphql", expect.objectContaining({body, credentials:"same-origin", mode:"same-origin", redirect:"error", headers:{"Content-Type":"application/json"}}));
  } finally { network.mockRestore(); }
});

it("allows only explicitly owned Form API entities, including every batch item", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockResolvedValue(Response.json({uuid:"ok"}, {status:201}));
  try {
    const send = resourceRequest([], new AbortController().signal, ["plan_event"]);
    const post = (value: unknown) => send({url:"/api/forms", method:"POST", body:JSON.stringify(value)});
    const own = {type:"plan_event", seats:3};
    const other = {type:"todo_edit", resourceId:"react_demo"};
    expect((await post(other)).status).toBe(403);
    expect((await post([own, other])).status).toBe(403);
    for (const invalid of [{}, null, [], [own, {}], {type:42}]) {
      expect((await post(invalid)).status).toBe(400);
    }
    expect(network).not.toHaveBeenCalled();
    expect((await post(own)).status).toBe(201);
    expect(network).toHaveBeenCalledWith("/api/forms", expect.objectContaining({
      body:JSON.stringify(own), method:"POST", redirect:"error", credentials:"same-origin", mode:"same-origin",
    }));
    network.mockResolvedValueOnce(Response.json([], {status:201}));
    expect((await post([own, own])).status).toBe(201);
  } finally { network.mockRestore(); }
});

it("allows only exact additional project fields, without prefix expansion", async () => {
  const network = vi.spyOn(globalThis,"fetch").mockResolvedValue(new Response("{}"));
  try {
    const send = resourceRequest([],new AbortController().signal,[],["other__db__items"]);
    expect((await send(request("{ alias: other__db__items { name } }"))).status).toBe(200);
    for (const q of ["{ other__db__items_more { name } }",
      "{ ...F } fragment F on Query { other__db__secret { name } }"]) {
      expect((await send(request(q))).status).toBe(403);
    }
    expect(network).toHaveBeenCalledTimes(1);
  } finally { network.mockRestore(); }
});

it("resolves selected files on host only for local types and the forms endpoint", async () => {
  const file = new File(["sample"],"a.csv");
  const network = vi.spyOn(globalThis,"fetch").mockResolvedValue(new Response("{}"));
  try {
    const send = resourceRequest([],new AbortController().signal,["local"],[],key => key==="valid" ? file : undefined);
    const msg = {url:"/api/forms",method:"POST",body:JSON.stringify({type:"local"}),upload:{field:"file",key:"valid"}};
    for (const invalid of [{...msg,url:"/graphql"},{...msg,body:'{"type":"other"}'},
      {...msg,upload:{field:"type",key:"valid"}},{...msg,upload:{field:"file",key:"expired"}}]) {
      expect((await send(invalid)).status).toBeGreaterThanOrEqual(400);
    }
    expect(network).not.toHaveBeenCalled();
    expect((await send(msg)).status).toBe(200);
    expect(network.mock.calls[0]![1]).toMatchObject({credentials:"same-origin", mode:"same-origin", redirect:"error"});
    const body = network.mock.calls[0]![1]!.body as FormData;
    expect(body.get("type")).toBe("local");
    expect((body.get("file") as File).name).toBe("a.csv");
    expect(network.mock.calls[0]![1]?.headers).toBeUndefined();
  } finally { network.mockRestore(); }
});
