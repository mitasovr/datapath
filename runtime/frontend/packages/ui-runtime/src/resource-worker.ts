import {runtimePath} from "./runtime-path";
import { resourceURL } from "./resource-location";
import { notifyRouterLocationChange, ROUTER_LOCATION_CHANGE_EVENT } from "./router";
import type { LocationBridge, LocationUpdate, PlacementUpdate } from "./resource-worker-entry";
import { resourceRequest } from "./resource-fetch";
import { ThreadWebWorker } from "@quilted/threads";
import type { run, ResourceEvent } from "./resource-worker-entry";

export function startResourceWorker(
  source: string,
  update: (message: unknown, output?: string) => void,
  onError: (message: string) => void,
  prefixes: readonly string[] = [],
  formTypes: readonly string[] = [],
  prefix?: string,
  queryFields: readonly string[] = [],
  file?: (key:string) => File | undefined,
  excluded: readonly string[] = [],
  standalone = true,
) {
  const worker = new Worker(runtimePath("/assets/resource-worker-entry.js"));
  const thread = ThreadWebWorker.from<{ run: typeof run }>(worker);
  const controller = new AbortController();
  let closed = false;

  let version = 0;
  let writing = false;
  const events = ["popstate", "hashchange", ROUTER_LOCATION_CHANGE_EVENT];
  function snapshot() {
    const href = window.location.href;
    if (prefix === undefined || !resourceURL(href, href, prefix, excluded)) return;
    return {href, version};
  }
  function changed() {
    if (closed || writing) return;
    version++;
    const next = snapshot();
    if (next) dispatch(next);
  }
  const bridge: LocationBridge | undefined = prefix !== undefined ? {
    prefix, excluded,
    async read() {
      const initial = !closed && snapshot();
      if (!initial) throw new Error("Inactive resource");
      return initial;
    },
    async write(from, href, mode, expected) {
      if (closed || !snapshot()) return;
      const safe = resourceURL(href, window.location.href, prefix, excluded);
      if (!safe || from !== window.location.href || expected !== version ||
          (mode !== "push" && mode !== "replace")) return changed();
      writing = true;
      try {
        window.history[mode === "push" ? "pushState" : "replaceState"](null, "", safe);
        notifyRouterLocationChange(window);
      } catch {
        writing = false;
        changed();
      } finally { writing = false; }
    },
  } : undefined;
  if (bridge) for (const type of events) window.addEventListener(type, changed);

  function close() {
    if (closed) return;
    closed = true;
    if (bridge) for (const type of events) window.removeEventListener(type, changed);
    controller.abort();
    thread.close();
    worker.terminate();
  }

  function fail() {
    if (closed) return;
    close();
    onError("Resource worker failed");
  }

  worker.onerror = fail;
  worker.onmessageerror = fail;
  const ready = thread.imports.run(source, async (records, output) => {
    if (closed) return;
    try {
      if (output === undefined) update(records);
      else update(records, output);
    } catch {
      fail();
    }
  }, resourceRequest(prefixes, controller.signal, formTypes, queryFields, file), bridge, queryFields, standalone).catch(fail);

  function dispatch(event: ResourceEvent | LocationUpdate | PlacementUpdate) {
    void ready.then((send) => {
      if (!closed && send) return send(event);
    }).catch(fail);
  }

  return { close, dispatch };
}
