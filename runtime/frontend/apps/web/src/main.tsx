import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { ResourceRenderer } from "@datapath/ui-runtime";
import type { RouterAdapter } from "@datapath/ui-runtime";
import type { CompiledResource } from "@datapath/contracts";
import "./styles.css";
import {
  projectUrl,
  resolveProjectLocation,
  type ProjectLocation,
  type RuntimeIndex,
} from "./resource-selection.js";

function notifyLocationChange() {
  window.dispatchEvent(new Event("popstate"));
}

function RuntimeApplication() {
  const [index, setIndex] = useState<RuntimeIndex>();
  const [resources, setResources] = useState<Record<string, CompiledResource>>();
  const [locationVersion, setLocationVersion] = useState(0);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    const locationChanged = () => setLocationVersion((value) => value + 1);
    window.addEventListener("popstate", locationChanged);
    async function load() {
      const indexResponse = await fetch("/runtime/index.json", {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!indexResponse.ok) throw new Error(`Runtime index returned ${indexResponse.status}`);
      const loadedIndex = await indexResponse.json() as RuntimeIndex;
      const location = resolveProjectLocation(new URL(window.location.href), loadedIndex);
      if (location.canonicalUrl) {
        window.history.replaceState(null, "", location.canonicalUrl);
      }
      const loaded = await Promise.all(loadedIndex.resources.map(async (entry) => {
        const response = await fetch(`/runtime/${entry.file}`, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error(`Resource config ${entry.id} returned ${response.status}`);
        }
        return [entry.id, await response.json() as CompiledResource] as const;
      }));
      setIndex(loadedIndex);
      setResources(Object.fromEntries(loaded));
    }
    load().catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    });
    return () => {
      controller.abort();
      window.removeEventListener("popstate", locationChanged);
    };
  }, []);

  let location: ProjectLocation | undefined;
  let locationError: string | undefined;
  try {
    location = index
      ? resolveProjectLocation(new URL(window.location.href), index)
      : undefined;
  } catch (reason) {
    locationError = reason instanceof Error ? reason.message : String(reason);
  }
  const router = useMemo<RouterAdapter | undefined>(() => {
    if (!index || !location) return undefined;
    const currentEntry = location.entry;
    return {
      getPathname: () => resolveProjectLocation(
        new URL(window.location.href), index,
      ).internalPath,
      subscribe(listener) {
        window.addEventListener("popstate", listener);
        return () => window.removeEventListener("popstate", listener);
      },
      navigate(internalUrl, history) {
        const method = history === "replace" ? "replaceState" : "pushState";
        window.history[method](null, "", projectUrl(currentEntry, internalUrl));
        notifyLocationChange();
      },
    };
  }, [index, location?.entry.id, locationVersion]);

  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (locationError) return <div className="dp-error" role="alert">{locationError}</div>;
  if (!index || !resources || !location || !router) {
    return <div className="dp-status">Loading runtime configuration…</div>;
  }
  const resource = resources[location.entry.id];
  if (!resource) {
    return <div className="dp-error" role="alert">Unknown runtime resource: {location.entry.id}</div>;
  }
  return <ResourceRenderer
    resource={resource}
    resources={resources}
    projectResources={index.resources.map((entry) => ({
      id: entry.id,
      isDefault: entry.isDefault,
      label: entry.label,
    }))}
    navigateResource={(resourceId, internalUrl, history) => {
      const target = index.resources.find((entry) => entry.id === resourceId);
      if (!target) throw new Error(`Unknown runtime resource: ${resourceId}`);
      const method = history === "replace" ? "replaceState" : "pushState";
      window.history[method](null, "", projectUrl(target, internalUrl));
      notifyLocationChange();
    }}
    router={router}
  />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RuntimeApplication />
  </StrictMode>,
);
