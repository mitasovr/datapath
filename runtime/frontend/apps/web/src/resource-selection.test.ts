// @vitest-environment happy-dom

import { describe, expect, test, vi } from "vitest";
import {
  createProjectRouterAdapter,
  resolveProjectLocation,
} from "./resource-selection.js";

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

  test("publishes the internal path, search, and hash through one stable snapshot", () => {
    window.history.replaceState(null, "", "/task-1?view=compact#summary");
    const router = createProjectRouterAdapter(window, index, index.resources[0]!);

    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=compact",
      hash: "#summary",
    });
    expect(router.getLocation()).toBe(router.getLocation());

    const listener = vi.fn();
    router.subscribe(listener);
    router.navigate("/task-1?view=full#details", "replace");

    expect(listener).toHaveBeenCalledOnce();
    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=full",
      hash: "#details",
    });
  });

  test("publishes an externally produced project location change", () => {
    window.history.replaceState(null, "", "/task-1?view=compact");
    const router = createProjectRouterAdapter(window, index, index.resources[0]!);
    const listener = vi.fn();
    router.subscribe(listener);

    window.history.replaceState(null, "", "/task-1?view=full#details");
    router.notifyLocationChange();

    expect(listener).toHaveBeenCalledOnce();
    expect(router.getLocation()).toEqual({
      pathname: "/task-1",
      search: "?view=full",
      hash: "#details",
    });
  });
});

describe("application routes", () => {
  const root = {...entry, prefix:"org/app"};
  const peer = {...entry, id:"library", prefix:"org/app/library", isDefault:false};
  const graph = {defaultResource:root.id, applicationIds:["data","library","news"], resources:[peer,root]};

  test("selects visible dependencies at exact segment boundaries with or without a mount", () => {
    const resolve = (path: string) => resolveProjectLocation(new URL(path, "https://example.test"), graph);
    expect(resolve("/org/app/")).toEqual({entry:root, internalPath:"/"});
    expect(resolve("/org/app/library?q=1#x")).toEqual({entry:peer, internalPath:"/"});
    expect(resolve("/org/app/library/book/1")).toEqual({entry:peer, internalPath:"/book/1"});
    expect(resolve("/org/app/library_extra")).toEqual({entry:root, internalPath:"/library_extra"});
    expect(resolve("/org/app/data")).toEqual({entry:root, internalPath:"/data"});
    expect(() => resolve("/org/application/library")).toThrow();
    expect(() => resolve("/org/app/library?resource=news")).toThrow();
    const standalone = {...graph, resources:[entry, {...peer, prefix:"library"}]};
    expect(resolveProjectLocation(new URL("https://example.test/library"), standalone).entry.id).toBe(peer.id);
  });

  test("does not allow the root router to write inside another resource", () => {
    window.history.replaceState(null, "", "/org/app/");
    const router = createProjectRouterAdapter(window, graph, root);
    for (const path of ["/library", "/library/nested", "/%6cibrary", "/a/../library"]) {
      expect(() => router.navigate(path, "push")).toThrow();
      expect(window.location.pathname).toBe("/org/app/");
    }
    router.navigate("/library_extra", "replace");
    expect(window.location.pathname).toBe("/org/app/library_extra");
  });
});
