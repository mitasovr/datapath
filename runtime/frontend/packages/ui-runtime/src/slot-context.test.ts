import {expect, test} from "vitest";
import {encodeContext} from "./slot-context";

test("context requires an object, allows shared JSON data and preserves special keys", () => {
  const part = {values:[1,"text",null,false]};
  const data = {a:part, b:part, ["__proto__"]:{safe:true}, constructor:"valid"};
  expect(JSON.parse(encodeContext(data))).toStrictEqual(data);
  expect(encodeContext(Object.create(null))).toBe("{}");
  for (const invalid of [null, [], 1, "x", false, undefined]) expect(() => encodeContext(invalid)).toThrow();
});

test("rejects lossy JSON before getters or toJSON can hide unsupported values", () => {
  let invoked = false;
  const cyclic: Record<string,unknown> = {};
  cyclic.loop = cyclic;
  for (const invalid of [
    undefined, Infinity, -Infinity, NaN, -0, 1n, () => {}, Symbol(), cyclic, new Date(), new Map(),
    new Set(), new Uint8Array([0]), new (class C {})(), [undefined], new Array(2),
    Object.assign([0],{other:true}), {[Symbol()]:1}, Object.defineProperty({},"hidden",{value:1}),
    {get field(){invoked = true; return 1;}}, {toJSON(){invoked = true; return 1;}},
  ]) expect(() => encodeContext({nested:[invalid]})).toThrow();
  expect(invoked).toBe(false);
});

test("rejects shared subtrees that expand beyond a mutation before copying the whole graph", () => {
  let item: unknown = {value:"data"};
  for (let depth = 0; depth < 14; depth++) item = {a:item,b:item};
  expect(() => encodeContext(item)).toThrow(/Invalid slot context/);
});
