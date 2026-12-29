import { observeBody } from "./resource-dom-updates";
import { installLocation, type Navigate } from "./resource-location";
import { GlobalWindow } from "happy-dom-without-node";
import type { RemoteMutationRecord } from "@remote-dom/core";
import type { ResourceEvent } from "./resource-worker-entry";

export async function createDOM(fetch: typeof globalThis.fetch) {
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
    CustomEvent: window.CustomEvent,
    Event: window.Event,
    Node: window.Node,
    HTMLElement: window.HTMLElement,
    Element: window.Element,
  });
  const elements = await import("@remote-dom/core/elements");

  Object.assign(window, { fetch });

  // MutationObserver cannot see assignments to the live value property.
  const prototype = window.HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(prototype, "value")!;
  const revisions = new WeakMap<object, number>();
  Object.defineProperty(prototype, "value", {
    ...descriptor,
    set(this: HTMLInputElement, text: string) {
      descriptor.set!.call(this, text);
      this.setAttribute("data-text", JSON.stringify([revisions.get(this) ?? 0, this.value]));
    },
  });

  const observe = (mutate: (records: readonly RemoteMutationRecord[]) => Promise<void>) => {
    const body = window.document.body;
    observeBody(body as unknown as Node, window.MutationObserver as unknown as typeof MutationObserver,
      elements, records => { void mutate(records); });

    return ({ id, path, type, bubbles, cancelable, detail, value, revision, selection }: ResourceEvent) => {
      let target: Node = body as unknown as Node;
      for (const index of path) {
        const child = target.childNodes[index];
        if (!child) return;
        target = child;
      }
      // A render may have replaced the target while the event was in transit.
      if (elements.remoteId(target) !== id) return;
      const options = { bubbles, detail, cancelable };
      if (type === "change") {
        if (target.nodeName !== "INPUT" || (target as HTMLInputElement).type !== "file") return;
        Object.defineProperty(target,"files",{configurable:true,value:selection ? [selection] : []});
        target.dispatchEvent(new window.Event(type, options) as unknown as Event);
        return;
      }
      if (type === "input") {
        if (target.nodeName !== "INPUT" || value === undefined || revision === undefined) return;
        revisions.set(target, revision);
        // Bypass React's instance setter just as a native user edit does.
        descriptor.set!.call(target, value);
        target.dispatchEvent(new window.Event(type, options) as unknown as Event);
        return;
      }
      const event = type.startsWith("focus") || type === "blur"
        ? new window.FocusEvent(type, options)
        : new window.MouseEvent(type, options);
      target.dispatchEvent(event as unknown as Event);
    };
  };
  function bind(href: string, prefix: string, send: Navigate, excluded?: readonly string[]) {
    return installLocation(window as unknown as Window, href, prefix, send, excluded);
  }
  return { observe, window, bind };
}
