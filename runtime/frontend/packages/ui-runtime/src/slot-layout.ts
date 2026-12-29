import type { SlotReport } from "./slots";

type State = SlotReport["state"];
type Contribution = { id: string; section: HTMLElement };

// Inspect only the filtered output. A nested marker alone is not content,
// but its independently updated shadow tree can later fill the outer slot.
export function hasContent(root: Element): boolean {
  return Array.from(root.childNodes).some(node => {
    if (node.nodeType === Node.TEXT_NODE) return Boolean(node.textContent?.trim());
    if (!(node instanceof Element) || node.hasAttribute("data-dp-proxy")) return false;
    if (node.hasAttribute("data-dp-layout")) return hasContent(node);
    if (node.hasAttribute("data-dp-slot") || node.hasAttribute("data-dp-content")) {
      return Boolean(node.shadowRoot?.childElementCount);
    }
    return true;
  });
}

export function createSlotLayout(marker: HTMLElement, report: (ids: string[], state: State) => void,
  changed?: () => void) {
  const decorated = marker.hasAttribute("data-dp-layout");
  const destinations = new Map<string, ShadowRoot>();
  const states = new Map<string, State>();
  // Insertion order records the first fill, not mount or registry order.
  // Keep the rank until the consumer removes its slot. A proxy that
  // unregisters releases its DOM and gets a new output ID on return.
  const order = new Map<string, Contribution | undefined>();
  let last: string | undefined;
  let closed = false;
  let queued = false;

  if (decorated) marker.style.display = "contents";
  else destinations.set("*", marker.attachShadow({mode:"open"}));

  function render() {
    queued = false;
    if (closed) return;
    const visible: Contribution[] = [];
    for (const [provider, output] of order) {
      if (!output) continue;
      if (states.get(provider) === "ready") visible.push(output);
      else output.section.remove();
    }
    const ids = visible.map(output => output.id);
    const values = [...states.values()];
    const state = ids.length ? "ready" : values.includes("pending") ? "pending" :
      values.includes("failed") ? "failed" : "empty";
    const signature = JSON.stringify([state, ids]);
    if (decorated && last !== signature) report(ids, state);
    last = signature;

    // Never reparent unchanged siblings. This protects focus and selection.
    for (const [key, target] of destinations) {
      const expected = key === "*" ? visible : visible.filter(item => item.id === key);
      if (target.host instanceof HTMLElement) {
        target.host.style.display = expected.length ? "contents" : "none";
      }
      expected.forEach(({section}, index) => {
        const before = target.children.item(index);
        if (section !== before) target.insertBefore(section, before);
      });
    }
    changed?.();
  }

  function schedule() {
    if (queued || closed) return;
    queued = true;
    queueMicrotask(render);
  }

  return {
    schedule,
    set(provider: string, state: State, output?: Contribution) {
      if (states.get(provider) === state) return;
      states.set(provider, state);
      if (state === "ready" && output) order.set(provider, output);
      if (state === "pending" || state === "failed") {
        order.get(provider)?.section.remove();
        if (order.has(provider)) order.set(provider, undefined);
      }
      schedule();
    },
    outlet(node: HTMLElement, key: string) {
      // Only a descendant of this slot can claim one of its outputs.
      if (!decorated || destinations.has(key) || (key === "*" && destinations.size) ||
          destinations.has("*") || (key !== "*" && ![...order.values()].some(entry => entry?.id === key))) return;
      const target = node.attachShadow({mode:"open"});
      destinations.set(key, target);
      schedule();
      return {close() {
        destinations.delete(key);
        target.replaceChildren();
        schedule();
      }};
    },
    close() {
      closed = true;
      for (const output of order.values()) output?.section.remove();
      destinations.clear();
      order.clear();
    },
  };
}
