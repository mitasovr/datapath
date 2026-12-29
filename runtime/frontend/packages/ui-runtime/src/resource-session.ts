import { createSlotLayout, hasContent } from "./slot-layout";
import { encodeContext } from "./slot-context";
import { z } from "zod";
import type { CompiledResource } from "@datapath/contracts";
import type { ApplicationRoutes } from "./resource-location";
import { resourceLinkURL } from "./resource-location";
import { connectResourceDOM } from "./resource-worker-dom";
import { mountResourceRoot } from "./resource-worker-styles";
import { startResourceWorker } from "./resource-worker";

export const resourceWorkerProps = z.object({
  styles: z.string().max(800_000).optional(),
  source: z.string().max(800_000),
}).strict();

export type SlotRegistry = Record<string, {hosts: readonly string[]; providers: readonly string[]}>;

type Receiver = ReturnType<typeof connectResourceDOM>;
interface Demand {
  name: string;
  mount(): void;
  unmount(): void;
}
interface Participant {
  connection: ReturnType<typeof startResourceWorker>;
  body: Receiver;
  proxies: Map<string, string>;
  demands: Set<Demand>;
  outputs: Map<string, Receiver>;
  styles?: string;
}

export function mountResourceSession(host: HTMLElement, page: CompiledResource, options: {
  resources?: Record<string, CompiledResource>;
  slotRegistry?: SlotRegistry;
  owners?: Readonly<Record<string, {id: string; scope: string}>>;
  prefix?: string;
  routes?: ApplicationRoutes;
  onError(message: string): void;
}) {
  const {resources, slotRegistry, routes, owners} = options;
  const live = new Map<string, Participant>();
  const failed = new Set<string>();
  const layouts = new WeakMap<Element, ReturnType<typeof createSlotLayout>>();
  let nextId = 0;
  let closed = false;

  function stop(id: string) {
    const participant = live.get(id);
    if (!participant) return;
    live.delete(id);
    participant.connection.close();
    for (const demand of participant.demands) demand.unmount();
    participant.body.close();
  }

  function close() {
    closed = true;
    for (const id of live.keys()) stop(id);
  }

  function register(owner: string, marker: HTMLElement, markerId: string, ancestry: readonly string[], changed?: () => void) {
    const outlet = marker.getAttribute("data-dp-content");
    if (outlet !== null) {
      const parent = marker.parentElement?.closest("[data-dp-slot]");
      return parent ? layouts.get(parent)?.outlet(marker, outlet) : undefined;
    }
    const proxy = marker.getAttribute("data-dp-proxy");
    const name = proxy ?? marker.getAttribute("data-dp-slot")!;
    const declaration = slotRegistry && Object.hasOwn(slotRegistry, name) ? slotRegistry[name] : undefined;
    if (proxy !== null) {
      const participant = live.get(owner);
      if (!participant || !declaration?.providers.includes(owner) || participant.proxies.has(name)) {
        console.warn("Undeclared or duplicate slot proxy", owner, name);
        return;
      }
      participant.proxies.set(name, markerId);
      for (const demand of participant.demands) if (demand.name === name) demand.mount();
      return {close() {
        participant.proxies.delete(name);
        for (const demand of participant.demands) if (demand.name === name) demand.unmount();
      }};
    }
    if (!declaration?.hosts.includes(owner)) {
      console.warn("Undeclared slot", owner, name);
      return;
    }
    // A provider's unplaced body is only a registration surface.
    if (!ancestry.length) return;
    const layout = createSlotLayout(marker, (ids,state) => {
      live.get(owner)?.connection.dispatch({slotReport:{marker:markerId, ids, state}});
    }, changed);
    layouts.set(marker, layout);
    const cleanups: (() => void)[] = [];
    const providers = declaration.providers;
    const updates = new Set<(value: string) => void>();
    let context: string | undefined;

    function activate() {
      for (const id of providers) {
        if (ancestry.includes(id)) {
          console.warn("Recursive slot", name, [...ancestry, id].join(" -> "));
          continue;
        }
        const resource = resources && Object.hasOwn(resources, id) ? resources[id] : undefined;
        if (!resource || resource.id !== id || failed.has(id)) {
          layout.set(id, "failed");
          continue;
        }
        layout.set(id, "pending");
        let provider: Participant;
        try {
          provider = live.get(id) ?? start(resource, false);
        } catch {
          failed.add(id);
          layout.set(id, "failed");
          console.warn("Slot provider could not start", id, name);
          continue;
        }
        let release: (() => void) | undefined;
        const demand: Demand = {
          name,
          mount() {
            const proxy = provider.proxies.get(name);
            if (release || closed || proxy === undefined || context === undefined) return;
            let placement = {id: String(++nextId), name, proxy, context};
            const section = document.createElement("section");
            const root = mountResourceRoot(section, provider.styles);
            const output = {id:placement.id, section};
            const changed = () => {
              if (provider.outputs.get(output.id) === dom) {
                layout.set(id, hasContent(root) ? "ready" : "empty", output);
              }
            };
            const receiver = connectResourceDOM(root, event => {
              if (provider.outputs.get(placement.id) === dom) {
                provider.connection.dispatch({...event, output:placement.id});
              }
            }, undefined, Boolean(resource.workerFormTypes?.length),
            (child, nodeId) => register(id, child, nodeId, [...ancestry, id], changed));
            const dom = {...receiver, update(records: unknown) {
              receiver.update(records);
              changed();
            }};
            provider.outputs.set(placement.id, dom);
            provider.connection.dispatch({placement, mounted:true});
            const refresh = (value: string) => {
              placement = {...placement, context:value};
              provider.connection.dispatch({placement, mounted:true});
            };
            updates.add(refresh);
            release = () => {
              updates.delete(refresh);
              provider.outputs.delete(placement.id);
              provider.connection.dispatch({placement, mounted:false});
              dom.close();
              section.remove();
            };
          },
          unmount() {
            layout.set(id, failed.has(id) ? "failed" : "pending");
            release?.();
            release = undefined;
          },
        };
        provider.demands.add(demand);
        cleanups.push(() => {
          provider.demands.delete(demand);
          demand.unmount();
        });
        if (provider.proxies.has(name)) demand.mount();
      }
    }

    function deactivate() {
      context = undefined;
      for (const cleanup of cleanups) cleanup();
      cleanups.length = 0;
    }

    return {
      close() {
        layouts.delete(marker);
        layout.close();
        deactivate();
      },
      update(raw: unknown) {
        let next: string;
        try {
          if (raw !== undefined && typeof raw !== "string") throw new TypeError();
          next = encodeContext(JSON.parse(raw ?? "{}"));
        } catch {
          deactivate();
          console.warn("Invalid slot context", owner, name);
          return;
        }
        if (next === context) return;
        const initial = context === undefined;
        context = next;
        if (initial) {
          activate();
          layout.schedule();
        } else for (const refresh of updates) refresh(next);
      },
    };
  }

  function start(resource: CompiledResource, standalone: boolean): Participant {
    const {id, workerFormTypes, workerQueryFields} = resource;
    const {source, styles} = resourceWorkerProps.parse(resource.ui);
    const prefix = standalone ? options.prefix : undefined;
    const entries = Object.entries(owners ?? {});
    const prefixes = entries.filter(([prefix, owner]) =>
      owner.id === id && !entries.some(([other, candidate]) =>
        candidate.id !== id && (other.startsWith(prefix) || prefix.startsWith(other))
      )
    ).map(([prefix]) => prefix);
    const root = standalone ? mountResourceRoot(host, styles) : document.createElement("div");
    const outputs = new Map<string, Receiver>();
    const body = connectResourceDOM(root, event => connection.dispatch(event),
      href => prefix !== undefined ? resourceLinkURL(href, window.location.href, prefix, routes) : undefined,
      Boolean(workerFormTypes?.length), (marker, nodeId) => register(id, marker, nodeId, standalone ? [id] : []));
    function file(key: string) {
      for (const dom of [body, ...outputs.values()]) {
        const selected = dom.file(key);
        if (selected) return selected;
      }
    }
    const connection = startResourceWorker(source, (records, output) => {
      if (closed || failed.has(id)) return;
      if (output === undefined) body.update(records);
      else outputs.get(output)?.update(records);
    }, message => {
      if (standalone) {
        close();
        options.onError(message);
      } else {
        failed.add(id);
        stop(id);
        console.warn(message, id);
      }
    }, prefixes, workerFormTypes, prefix, workerQueryFields, file,
    routes && prefix === routes.base ? routes.dependencies : [], standalone);
    const participant: Participant = {connection, body, styles, outputs, proxies:new Map(), demands:new Set()};
    live.set(id, participant);
    return participant;
  }

  start(page, true);
  return close;
}
