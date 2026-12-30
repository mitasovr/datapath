import {runtimePath} from "./runtime-path";
import { resourceURL } from "./resource-location";
import type { LocationBridge, LocationUpdate, PlacementUpdate } from "./resource-worker-entry";
import { resourceRequest } from "./resource-fetch";
import { ThreadWebWorker } from "@quilted/threads";
import type { run, ResourceEvent } from "./resource-worker-entry";

declare const RESOURCE_WORKER_URL: string;
const workerPath = typeof RESOURCE_WORKER_URL === "undefined" ? "/assets/resource-worker-entry.js" : RESOURCE_WORKER_URL;
const LOCATION_CHANGE = "datapath:locationchange";

export function startResourceWorker(
  source: string,
  update: (message: unknown, output?: string) => void,
  onError: (message: string) => void,
  prefixes: readonly string[] = [],
  formTypes: readonly string[] = [],
  prefix?: string,
  queryFields: readonly string[] = [],
  file?: (key:string) => File | undefined,
  standalone = true,
) {
  const worker = new Worker(runtimePath(workerPath));
  const thread = ThreadWebWorker.from<{ run: typeof run }>(worker);
  const controller = new AbortController();
  let closed = false;

  let version = 0;
  let writing = false;
  const events = ["popstate", "hashchange", LOCATION_CHANGE];
  function snapshot() {
    const href = window.location.href;
    if (prefix === undefined || !resourceURL(href, href, prefix)) return;
    return {href, version};
  }
  function changed() {
    if (closed || writing) return;
    version++;
    const next = snapshot();
    if (next) dispatch(next);
  }
  const bridge: LocationBridge | undefined = prefix !== undefined ? {
    prefix,
    async read() {
      const initial = !closed && snapshot();
      if (!initial) throw new Error("Inactive resource");
      return initial;
    },
    async write(from, href, mode, expected) {
      if (closed || !snapshot()) return;
      const safe = resourceURL(href, window.location.href, prefix);
      if (!safe || from !== window.location.href || expected !== version ||
          (mode !== "push" && mode !== "replace")) return changed();
      writing = true;
      try {
        window.history[mode === "push" ? "pushState" : "replaceState"](null, "", safe);
        window.dispatchEvent(new Event(LOCATION_CHANGE));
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
