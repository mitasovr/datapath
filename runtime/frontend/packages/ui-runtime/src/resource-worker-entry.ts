import "ses";
import type { Placement, SlotReport } from "./slots";
import type { createDOM } from "./resource-dom-environment";
import { workerFetch, type ResourceRequest } from "./resource-fetch";
import { ThreadWebWorker } from "@quilted/threads";
import type { ResourceMutation } from "./resource-dom-updates";

// Bundled separately so Happy DOM captures the compartment global, never the Worker.
declare const RESOURCE_DOM_SOURCE: string;

lockdown();

function schedule(timer: typeof setTimeout | typeof setInterval) {
  return (callback: () => void, delay = 0, ...args: unknown[]) => {
    if (typeof callback !== "function") throw new TypeError("Expected a callback");
    return timer(() => Reflect.apply(callback, undefined, args), delay);
  };
}

export type PlacementUpdate = { placement: Placement; mounted: boolean } | { slotReport: SlotReport };

export interface ResourceEvent {
  output?: string;
  id: string;
  path: number[];
  type: string;
  bubbles: boolean;
  cancelable: boolean;
  detail: number;
  value?: string;
  revision?: number;
  selection?: {key:string; name:string};
}

export interface LocationBridge {
  prefix: string;
  excluded?: readonly string[];
  read: () => Promise<{href: string; version: number}>;
  write: (from: string, href: string, mode: "push" | "replace", version: number) => Promise<void>;
}
export type LocationUpdate = { href: string; version: number };

export async function run(source: string, mutate: (records: readonly ResourceMutation[], output?: string) => Promise<void>,
  request: ResourceRequest, bridge?: LocationBridge, queryFields: readonly string[] = [], standalone = true) {
  if (typeof source !== "string" || source.length > 800_000) throw new Error();
  const compartment = new Compartment({
    Float32Array, Float64Array, TextEncoder, TextDecoder, URL, URLSearchParams,
    ReadableStream, WritableStream, TransformStream,
    Date, Math, performance: harden({ now: () => performance.now() }),
    setTimeout: schedule(setTimeout), setInterval: schedule(setInterval),
    clearTimeout: (id: number) => clearTimeout(id),
    clearInterval: (id: number) => clearInterval(id),
    queueMicrotask: (callback: () => void) => queueMicrotask(() => callback()),
  });
  const setup: typeof createDOM = compartment.evaluate(RESOURCE_DOM_SOURCE);
  const fetch = workerFetch(request);
  const { observe, window, bind } = await setup(fetch, standalone);
  let sync: ((href: string) => void) | undefined;
  let version = -1;
  if (bridge) {
    // Read after DOM setup, immediately before evaluating any resource code.
    const snapshot = await bridge.read();
    version = snapshot.version;
    sync = bind(snapshot.href, bridge.prefix, (from, href, mode) => {
      void bridge.write(from, href, mode, version);
    }, bridge.excluded);
    Object.defineProperties(compartment.globalThis, {
      location: {get: () => window.location, set: (href: string) => window.location.assign(href)},
      history: {value: window.history},
    });
  }
  Object.assign(compartment.globalThis, { window, document: window.document, fetch });
  Object.assign(window, {
    workerQueryFields: [...queryFields],
    async uploadFile(type:string, field:string, key:string) {
      if ([type,field,key].some(value => typeof value !== "string")) throw new TypeError("Invalid upload");
      const reply = await request({url:"/api/forms",method:"POST",body:JSON.stringify({type}),upload:{field,key}});
      return new Response(reply.body, {status:reply.status,headers:{"Content-Type":reply.contentType}});
    },
  });
  compartment.evaluate(source);
  const dispatch = observe(mutate);
  return (message: ResourceEvent | LocationUpdate | PlacementUpdate) => {
    if ("href" in message) {
      if (message.version > version) {
        version = message.version;
        sync?.(message.href);
      }
    } else dispatch(message);
  };
}

ThreadWebWorker.self.export({ run });
