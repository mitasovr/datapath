import { RestSetup } from "./rest-setup";
import { ConnectionSetup } from "./connection-setup";
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ResourceScopeContext, GraphqlResourceIdsContext, ResourceRenderer } from "@datapath/ui-runtime";
import type { CompiledResource } from "@datapath/contracts";
import "./styles.css";
import { watchRuntimeConfiguration } from "./runtime-config.js";
import {
  resolveProjectLocation,
  type ProjectLocation,
  type RuntimeIndex,
} from "./resource-selection.js";

function RuntimeApplication() {
  const [index, setIndex] = useState<RuntimeIndex>();
  const [resources, setResources] = useState<Record<string, CompiledResource>>();
  const [, setLocationVersion] = useState(0);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const locationChanged = () => setLocationVersion((value) => value + 1);
    window.addEventListener("popstate", locationChanged);
    window.addEventListener("hashchange", locationChanged);
    const stop = watchRuntimeConfiguration(({ index: loadedIndex, resources: loadedResources }) => {
      resolveProjectLocation(new URL(window.location.href), loadedIndex);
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
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (locationError) return <div className="dp-error" role="alert">{locationError}</div>;
  if (!index || !resources || !location) {
    return <div className="dp-status">Loading runtime configuration…</div>;
  }
  const resource = resources[location.entry.id];
  if (!resource) {
    return <div className="dp-error" role="alert">Unknown runtime resource: {location.entry.id}</div>;
  }
  return <GraphqlResourceIdsContext.Provider value={index.graphqlResources}>
    {location.entry.restConnections && <RestSetup key={location.entry.id} resource={location.entry.id}
      refresh={() => window.location.reload()} />}
    <ResourceScopeContext.Provider value={{...location.entry, resources, slotRegistry:index.slotRegistry}}>
      <ResourceRenderer resource={resource}/>
    </ResourceScopeContext.Provider>
  </GraphqlResourceIdsContext.Provider>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RuntimeApplication /><ConnectionSetup />
  </StrictMode>,
);
