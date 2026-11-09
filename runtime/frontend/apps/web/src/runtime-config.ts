import type { CompiledResource } from "@datapath/contracts";
import type { RuntimeIndex } from "./resource-selection.js";

export interface RuntimeConfiguration {
  index: RuntimeIndex;
  resources: Record<string, CompiledResource>;
}

/** Load a complete configuration generation, optionally checking for changes. */
export function watchRuntimeConfiguration(
  onConfiguration: (configuration: RuntimeConfiguration) => void,
  onError: (error: Error, hasConfiguration: boolean) => void,
  intervalMs?: number,
) {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let currentRevision: string | undefined;
  let current: RuntimeConfiguration | undefined;

  function configUrl(path: string): string {
    if (!/^[A-Za-z0-9._/-]+$/.test(path) || path.startsWith("/") || path.split("/").includes("..")) {
      throw new Error("Invalid runtime configuration path");
    }
    return `/runtime/${path}`;
  }

  async function read(path: string) {
    const response = await fetch(configUrl(path), { cache: "no-store", signal: controller.signal });
    if (!response.ok) throw new Error(`Runtime configuration ${path} returned ${response.status}`);
    return response.json();
  }

  async function poll() {
    try {
      const response = await fetch("/runtime/revision.json", { cache: "no-store", signal: controller.signal });
      let indexPath = "index.json";
      let revision = "legacy";
      if (response.ok) {
        const pointer = await response.json() as { revision: string; index: string };
        if (typeof pointer.revision !== "string" || !pointer.revision) throw new Error("Invalid runtime revision");
        revision = pointer.revision;
        indexPath = pointer.index;
      } else if (response.status !== 404) {
        throw new Error(`Runtime revision returned ${response.status}`);
      }
      if (revision !== currentRevision) {
        const index = await read(indexPath) as RuntimeIndex;
        const entries = await Promise.all(index.resources.map(async (entry) => {
          const resource = await read(entry.file) as CompiledResource;
          if (resource.id !== entry.id) throw new Error(`Resource identity mismatch: ${entry.id}`);
          const previous = current?.resources[entry.id];
          return [entry.id, previous && JSON.stringify(previous) === JSON.stringify(resource) ? previous : resource] as const;
        }));
        if (!controller.signal.aborted) {
          const next = { index, resources: Object.fromEntries(entries) };
          onConfiguration(next);
          current = next;
          currentRevision = revision;
        }
      }
    } catch (reason) {
      if (!controller.signal.aborted) onError(reason instanceof Error ? reason : new Error(String(reason)), Boolean(current));
    } finally {
      if (!controller.signal.aborted && intervalMs !== undefined) {
        timer = setTimeout(() => void poll(), intervalMs);
      }
    }
  }
  void poll();
  return () => { controller.abort(); if (timer !== undefined) clearTimeout(timer); };
}
