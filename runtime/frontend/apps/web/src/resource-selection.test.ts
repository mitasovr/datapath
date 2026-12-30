// @vitest-environment happy-dom

import { describe, expect, test } from "vitest";
import { resolveProjectLocation } from "./resource-selection.js";

const entry = { id: "news", label: "news", file: "resources/news.json", prefix: "", isDefault: true };
const index = {defaultResource: "news", resources: [entry]};

describe("single resource routing", () => {
  test("opens at the domain root without a resource redirect", () => {
    expect(resolveProjectLocation(new URL("https://news.example.test/?a=b#c"), index))
      .toEqual({entry, internalPath: "/"});
    expect(resolveProjectLocation(new URL("https://example.test/task%201"), index).internalPath).toBe("/task%201");
    expect(() => resolveProjectLocation(new URL("https://example.test/?resource=other"), index)).toThrow();
  });

  test("rejects a project catalog, even with a matching prefix", () => {
    expect(() => resolveProjectLocation(new URL("https://example.test/"), {
      ...index, resources: [entry, {...entry,id:"peer",prefix:"peer"}],
    })).toThrow();
  });

  test("uses a nested base as a segment boundary", () => {
    const nested = {...index, resources: [{...entry, prefix:"org/news"}]};
    expect(resolveProjectLocation(new URL("https://example.test/org/news/"), nested).internalPath).toBe("/");
    expect(() => resolveProjectLocation(new URL("https://example.test/org/newsroom"), nested)).toThrow();
  });

});

describe("application routes", () => {
  const root = {...entry, prefix:"org/app"};
  const peer = {...entry, id:"library", prefix:"org/app/library", isDefault:false};
  const graph = {defaultResource:root.id, applicationIds:["data","library","news"], resources:[peer,root]};

  test("keeps dependency IDs and subpaths in the root, including old indexes", () => {
    const resolve = (path: string) => resolveProjectLocation(new URL(path, "https://example.test"), graph);
    expect(resolve("/org/app/")).toEqual({entry:root, internalPath:"/"});
    expect(resolve("/org/app/library?q=1#x")).toEqual({entry:root, internalPath:"/library"});
    expect(resolve("/org/app/library/book/1")).toEqual({entry:root, internalPath:"/library/book/1"});
    expect(resolve("/org/app/library_extra")).toEqual({entry:root, internalPath:"/library_extra"});
    expect(resolve("/org/app/data")).toEqual({entry:root, internalPath:"/data"});
    expect(() => resolve("/org/application/library")).toThrow();
    expect(() => resolve("/org/app/library?resource=news")).toThrow();
    const standalone = {...graph, resources:[entry, {...peer, prefix:"library"}]};
    expect(resolveProjectLocation(new URL("https://example.test/library"), standalone).entry.id).toBe(root.id);
  });

  test("the root can use dependency names but cannot enter service paths", () => {
    const resolve = (path: string) => resolveProjectLocation(new URL("https://example.test/org/app" + path), graph);
    for (const path of ["/library", "/library/nested", "/%6cibrary", "/a/../library"]) {
      expect(resolve(path).internalPath).toBe(new URL(path, window.location.origin).pathname);
    }
    for (const path of ["/api/forms","/runtime","/assets/app","/graphql","/health","/gr%61phql","/?resource=library"]) {
      expect(() => resolve(path)).toThrow();
    }
  });
});
