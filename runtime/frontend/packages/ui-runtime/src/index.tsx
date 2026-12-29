export type { SlotRegistry } from "./resource-session";
export { runtimePrefix, runtimePath } from "./runtime-path";
export { resourceURL } from "./resource-location";
import React, { useSyncExternalStore } from "react";
import type { CompiledResource } from "@datapath/contracts";
import { matchRouteTree, type RouterAdapter } from "./router";
import { ResourceWorker, resourceWorkerProps } from "./resource-worker-view";

export { GraphqlResourceIdsContext, ResourceScopeContext } from "./graphql-resource-ids";
export { ROUTER_LOCATION_CHANGE_EVENT, notifyRouterLocationChange } from "./router";
export type { RouterAdapter, RouterLocation } from "./router";

export function ResourceRenderer({resource, router}: {
  resource: CompiledResource;
  router: RouterAdapter;
}) {
  const {pathname} = useSyncExternalStore(router.subscribe, router.getLocation);
  if (resource.ui === undefined) {
    return <div className="dp-status">This resource has no UI</div>;
  }
  if (resource.routes && !matchRouteTree(resource.routes, pathname)) {
    return <div className="dp-error" role="alert">Route not found: {pathname}</div>;
  }
  const parsed = resourceWorkerProps.safeParse(resource.ui);
  if (!parsed.success) return <div className="dp-error" role="alert">Invalid resource interface</div>;
  return <ResourceWorker key={resource.id} props={parsed.data} resourceId={resource.id}
    formTypes={resource.workerFormTypes} queryFields={resource.workerQueryFields}/>;
}
