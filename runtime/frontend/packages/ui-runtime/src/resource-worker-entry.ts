import { ThreadWebWorker } from "@quilted/threads";
import type { RemoteMutationRecord } from "@remote-dom/core";
import { GlobalWindow, PropertySymbol } from "happy-dom-without-node";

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
  const { RemoteMutationObserver, updateRemoteElementEventListener } =
    await import("@remote-dom/core/elements");

  // One remote callback per event type. Happy DOM handles individual listeners and once.
  const prototype = window.Element.prototype;
  const { addEventListener, removeEventListener } = prototype;
  prototype.addEventListener = function (type, listener, options) {
    const first = !this[PropertySymbol.listeners][type]?.length;
    addEventListener.call(this, type, listener, options);
    if (first) {
      updateRemoteElementEventListener(this as unknown as Element, type, (detail) => {
        this.dispatchEvent(new window.CustomEvent(type, { detail, bubbles: true }));
      });
    }
  };
  prototype.removeEventListener = function (type, listener) {
    removeEventListener.call(this, type, listener);
    if (!this[PropertySymbol.listeners][type]?.length) {
      updateRemoteElementEventListener(this as unknown as Element, type, undefined);
    }
  };

  const execute = new Function("window", "document", `"use strict";\n${source}`);
  execute(window, window.document);
  const observer = new RemoteMutationObserver({
    mutate(records) { void mutate(records); },
    call() { throw new Error("Remote DOM methods are unsupported"); },
  });
  observer.observe(window.document.body as unknown as Node);
}

ThreadWebWorker.self.export({ run });
