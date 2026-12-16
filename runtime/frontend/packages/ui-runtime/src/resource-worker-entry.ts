import "ses";
import type { createDOM } from "./resource-dom-environment";
import { workerFetch, type ResourceRequest } from "./resource-fetch";
import { ThreadWebWorker } from "@quilted/threads";
import type { RemoteMutationRecord } from "@remote-dom/core";

// Bundled separately so Happy DOM captures the compartment global, never the Worker.
declare const RESOURCE_DOM_SOURCE: string;

lockdown();

function schedule(timer: typeof setTimeout | typeof setInterval) {
  return (callback: () => void, delay = 0, ...args: unknown[]) => {
    if (typeof callback !== "function") throw new TypeError("Expected a callback");
    return timer(() => Reflect.apply(callback, undefined, args), delay);
  };
}

export interface ResourceEvent {
  id: string;
  path: number[];
  type: string;
  bubbles: boolean;
  cancelable: boolean;
  detail: number;
}

export async function run(source: string, mutate: (records: readonly RemoteMutationRecord[]) => Promise<void>, request: ResourceRequest) {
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
  const { observe, window } = await setup(fetch);
  Object.assign(compartment.globalThis, { window, document: window.document, fetch });
  compartment.evaluate(source);
  return observe(mutate);
}

ThreadWebWorker.self.export({ run });
