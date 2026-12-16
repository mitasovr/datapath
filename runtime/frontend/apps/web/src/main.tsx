import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { ResourceScopeContext, GraphqlResourceIdsContext, ResourceRenderer } from "@datapath/ui-runtime";
import type { RouterAdapter } from "@datapath/ui-runtime";
import type { CompiledResource } from "@datapath/contracts";
import "./styles.css";
import { watchRuntimeConfiguration } from "./runtime-config.js";
import {
  createProjectRouterAdapter,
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
    const locationChanged = () => setLocationVersion((value) => value + 1);
    window.addEventListener("popstate", locationChanged);
    window.addEventListener("hashchange", locationChanged);
    const stop = watchRuntimeConfiguration(({ index: loadedIndex, resources: loadedResources }) => {
      const location = resolveProjectLocation(new URL(window.location.href), loadedIndex);
      if (location.canonicalUrl) {
        window.history.replaceState(null, "", location.canonicalUrl);
      }
      setIndex(loadedIndex);
      setResources(loadedResources);
      setError(undefined);
    }, (reason, hasConfiguration) => {
      if (!hasConfiguration) setError(reason.message);
    }, import.meta.env.DEV ? 1000 : undefined);
    return () => {
      stop();
      window.removeEventListener("popstate", locationChanged);
      window.removeEventListener("hashchange", locationChanged);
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
    return createProjectRouterAdapter(window, index, location.entry);
  }, [index, location?.entry.id, locationVersion]);

  const linkPrefixes = useMemo(() => index?.resources.map(entry => entry.prefix) ?? [], [index]);
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (locationError) return <div className="dp-error" role="alert">{locationError}</div>;
  if (!index || !resources || !location || !router) {
    return <div className="dp-status">Loading runtime configuration…</div>;
  }
  const resource = resources[location.entry.id];
  if (!resource) {
    return <div className="dp-error" role="alert">Unknown runtime resource: {location.entry.id}</div>;
  }
  return <GraphqlResourceIdsContext.Provider value={index.graphqlResources}>
    <ResourceScopeContext.Provider value={{...location.entry, linkPrefixes}}>
    <ResourceRenderer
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
    />
    </ResourceScopeContext.Provider>
  </GraphqlResourceIdsContext.Provider>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RuntimeApplication />
  </StrictMode>,
);
