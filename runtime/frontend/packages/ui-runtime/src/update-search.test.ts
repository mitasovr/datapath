// @vitest-environment happy-dom

import { describe, expect, test, vi } from "vitest";
import type { SearchParameterDeclarations } from "@datapath/contracts";
import { ActionDispatcher } from "./actions.js";
import { type RouterAdapter } from "./router.js";
import { createUpdateSearchActionHandler } from "./update-search.js";

const declarations: SearchParameterDeclarations = {
  interval: { type: "enum", values: ["1h", "24h"], default: "24h" },
  tag: { type: "array", items: { type: "string", allowEmpty: false }, default: [] },
};

function routerAt(search: string, hash = "#summary") {
  const navigate = vi.fn<RouterAdapter["navigate"]>();
  const router: RouterAdapter = {
    getLocation: () => ({ pathname: "/tasks", search, hash }),
    subscribe: () => () => undefined,
    notifyLocationChange: vi.fn(),
    navigate,
  };
  return { navigate, router };
}

describe("updateSearch action", () => {
  test("atomically sets and removes values while preserving unknown repeated keys and hash", async () => {
    const { navigate, router } = routerAt(
      "?foreign=one&foreign=two&interval=1h&tag=old&removeMe=yes",
    );
    const dispatcher = new ActionDispatcher({
      updateSearch: createUpdateSearchActionHandler(router, declarations),
    });

    await dispatcher.dispatch({
      type: "updateSearch",
      set: { interval: "24h", tag: ["backend", "urgent"] },
      remove: ["removeMe"],
      history: "replace",
    }, {});

    expect(navigate).toHaveBeenCalledWith(
      "/tasks?foreign=one&foreign=two&interval=24h&tag=backend&tag=urgent#summary",
      "replace",
    );
  });

  test("materializes values and skips navigation when the URL does not change", async () => {
    const { navigate, router } = routerAt("?interval=1h");
    const dispatcher = new ActionDispatcher({
      updateSearch: createUpdateSearchActionHandler(router, declarations),
    });

    await dispatcher.dispatch({
      type: "updateSearch",
      set: { interval: { $context: ["value"] } },
    }, { value: "1h" });

    expect(navigate).not.toHaveBeenCalled();
  });

  test("rejects undeclared or invalid set values without changing the URL", async () => {
    const { navigate, router } = routerAt("?interval=1h");
    const handler = createUpdateSearchActionHandler(router, declarations);

    await expect(handler({ type: "updateSearch", set: { missing: "value" } }))
      .rejects.toThrow("Unknown search parameter");
    await expect(handler({ type: "updateSearch", set: { interval: "7d" } }))
      .rejects.toThrow("invalid value");
    expect(navigate).not.toHaveBeenCalled();
  });
});
