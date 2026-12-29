import { observeBody } from "./resource-dom-updates";
import { installLocation, type Navigate } from "./resource-location";
import { GlobalWindow } from "happy-dom-without-node";
import type { ResourceMutation } from "./resource-dom-updates";
import type { Placement, SlotReport } from "./slots";
import type { PlacementUpdate, ResourceEvent } from "./resource-worker-entry";

export async function createDOM(fetch: typeof globalThis.fetch, standalone = true) {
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

  const listeners = new Set<() => void>();
  const outputs = new Map<string, {root: Node; close: () => void}>();
  const watchers = new Map<string, (report: SlotReport) => void>();
  let placements: Placement[] = [];
  type Mutate = (records: readonly ResourceMutation[], output?: string) => Promise<void>;
  let send: Mutate;
  const Observer = window.MutationObserver as unknown as typeof MutationObserver;
  const resourceSlots: Window["resourceSlots"] = {
    standalone,
    identify: elements.remoteId,
    watch(node, receive) {
      const id = elements.remoteId(node);
      watchers.set(id, receive);
      return () => { watchers.delete(id); };
    },
    snapshot: () => placements,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    attach(id, root) {
      const placement = placements.find(item => item.id === id);
      if (!placement || outputs.has(id) ||
          root.parentElement?.getAttribute("data-dp-proxy") !== placement.name ||
          elements.remoteId(root.parentElement) !== placement.proxy) return () => {};
      // A null first render has no mutation to send. Acknowledge it so
      // the host can distinguish an empty branch from a pending proxy.
      const stop = observeBody(root, Observer, elements, records => { void send(records, id); });
      if (!root.hasChildNodes()) void send([], id);
      const close = () => {
        stop();
        if (outputs.get(id)?.root === root) outputs.delete(id);
      };
      outputs.set(id, {root, close});
      return close;
    },
  };
  Object.assign(window, {resourceSlots});

  const observe = (mutate: Mutate) => {
    send = mutate;
    const body = window.document.body as unknown as Node;
    observeBody(body, Observer, elements, records => { void mutate(records); });

    return (event: ResourceEvent | PlacementUpdate) => {
      if ("slotReport" in event) {
        watchers.get(event.slotReport.marker)?.(event.slotReport);
        return;
      }
      if ("placement" in event) {
        const {placement, mounted} = event;
        if (!mounted) outputs.get(placement.id)?.close();
        const current = placements.findIndex(p => p.id === placement.id);
        if (!mounted) placements = placements.filter(p => p.id !== placement.id);
        else if (current < 0) placements = [...placements, placement];
        else placements = placements.map(p => p.id === placement.id ? placement : p);
        for (const listener of listeners) listener();
        return;
      }
      const { id, path, type, bubbles, cancelable, detail, value, revision, selection, output } = event;
      const root = output === undefined ? body : outputs.get(output)?.root;
      if (!root) return;
      let target: Node = root;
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
      const remoteEvent = type.startsWith("focus") || type === "blur"
        ? new window.FocusEvent(type, options)
        : new window.MouseEvent(type, options);
      target.dispatchEvent(remoteEvent as unknown as Event);
    };
  };
  function bind(href: string, prefix: string, send: Navigate, excluded?: readonly string[]) {
    return installLocation(window as unknown as Window, href, prefix, send, excluded);
  }
  return { observe, window, bind };
}
