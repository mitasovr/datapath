import { ThreadWebWorker } from "@quilted/threads";
import type { RemoteMutationRecord } from "@remote-dom/core";
import { GlobalWindow } from "happy-dom-without-node";

export interface ResourceEvent {
  id: string;
  path: number[];
  type: string;
  bubbles: boolean;
  cancelable: boolean;
  detail: number;
}

export async function run(source: string, mutate: (records: readonly RemoteMutationRecord[]) => Promise<void>) {
  if (typeof source !== "string" || source.length > 800_000) throw new Error();
  const window = new GlobalWindow({
    settings: {
      disableJavaScriptEvaluation: true,
      disableJavaScriptFileLoading: true,
      disableCSSFileLoading: true,
      disableIframePageLoading: true,
    },
  });
  // Shopify reads these constructors at module initialization.
  Object.assign(globalThis, {
    MutationObserver: window.MutationObserver,
    HTMLElement: window.HTMLElement,
    Element: window.Element,
  });
  const { RemoteMutationObserver, remoteId } = await import("@remote-dom/core/elements");

  const execute = new Function("window", "document", `"use strict";\n${source}`);
  execute(window, window.document);
  const observer = new RemoteMutationObserver({
    mutate(records) { void mutate(records); },
    call() { throw new Error("Remote DOM methods are unsupported"); },
  });
  const body = window.document.body;
  observer.observe(body as unknown as Node);

  return ({ id, path, type, bubbles, cancelable, detail }: ResourceEvent) => {
    let target: Node = body as unknown as Node;
    for (const index of path) {
      const child = target.childNodes[index];
      if (!child) return;
      target = child;
    }
    // A render may have replaced the target while the event was in transit.
    if (remoteId(target) !== id) return;
    const options = { bubbles, detail, cancelable };
    const event = type.startsWith("focus") || type === "blur"
      ? new window.FocusEvent(type, options)
      : new window.MouseEvent(type, options);
    target.dispatchEvent(event as unknown as Event);
  };
}

ThreadWebWorker.self.export({ run });
