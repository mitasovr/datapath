import type { SearchParameterDeclarations } from "@datapath/contracts";
import type { ActionHandler, MaterializedAction } from "./actions.js";
import type { RouterAdapter } from "./router.js";
import { writeSearchParameters } from "./search-params.js";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function createUpdateSearchActionHandler(
  router: RouterAdapter,
  declarations: SearchParameterDeclarations,
): ActionHandler {
  return async (action: MaterializedAction) => {
    if (action.type !== "updateSearch") throw new TypeError("Expected an updateSearch action");
    const set = action.set ?? {};
    const remove = action.remove ?? [];
    const history = action.history ?? "push";
    if (!isRecord(set)) throw new TypeError("updateSearch set must be an object");
    if (!Array.isArray(remove) || !remove.every((name) => typeof name === "string" && name)) {
      throw new TypeError("updateSearch remove must be an array of parameter names");
    }
    if (history !== "push" && history !== "replace") {
      throw new TypeError("updateSearch history must be push or replace");
    }
    const selected: SearchParameterDeclarations = {};
    for (const name of Object.keys(set)) {
      const declaration = declarations[name];
      if (!declaration) throw new TypeError(`Unknown search parameter: ${name}`);
      selected[name] = declaration;
    }
    const location = router.getLocation();
    const next = new URLSearchParams(location.search);
    for (const name of remove) next.delete(name);
    const written = writeSearchParameters(selected, set, next);
    const serialized = written.toString();
    const url = `${location.pathname}${serialized ? `?${serialized}` : ""}${location.hash}`;
    const current = `${location.pathname}${location.search}${location.hash}`;
    if (url !== current) router.navigate(url, history);
  };
}
