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
      "{ __schema { types { name } } }",
      `mutation { ${own} { price } }`,
      `subscription { ${own} { price } }`,
      `query A { ${own} { price } } query B { other { secret } }`,
    ]) expect((await send(request(query))).status).toBe(403);
    expect((await send(request("{"))).status).toBe(400);
    expect((await send({...request("{}"), url:"https://other"})).status).toBe(403);
    expect((await send({...request("{}"), method:"GET"})).status).toBe(405);
    expect(network).not.toHaveBeenCalled();
  } finally { network.mockRestore(); }
});

it("transports variables and HTTP responses but ignores untrusted headers", async () => {
  const network = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response('{"errors":[]}', {status:429}));
  try {
    const fetch = workerFetch(resourceRequest(["demo__pricing__"], new AbortController().signal));
    const body = JSON.stringify({ query: `query Rates($n:Int!){ ...F } fragment F on Query { rates:${own}(limit:$n, where:{price:{_gt:0}}, order_by:[{price:asc}]){price plan { label }} }`, variables:{n:2} });
    const result = await fetch("/graphql", {method:"POST", headers:{"x-hasura-role":"admin"}, body});
    expect(result.status).toBe(429);
    const multi = `query A { ${own} { price } } query B { ${own} { label } }`;
    expect((await fetch("/graphql", {method:"POST",
      body: JSON.stringify({query:multi, operationName:"B"})})).status).toBe(429);
    expect(await result.json()).toEqual({errors:[]});
    expect(network).toHaveBeenCalledWith("/graphql", expect.objectContaining({body, redirect:"error", headers:{"Content-Type":"application/json"}}));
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
      body:JSON.stringify(own), method:"POST", redirect:"error", credentials:"omit",
    }));
    network.mockResolvedValueOnce(Response.json([], {status:201}));
    expect((await post([own, own])).status).toBe(201);
  } finally { network.mockRestore(); }
});
