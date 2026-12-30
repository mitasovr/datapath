export type { SlotRegistry } from "./resource-session";
export { runtimePrefix, runtimePath } from "./runtime-path";
export { resourcePath, resourceURL } from "./resource-location";
import React from "react";
import type { CompiledResource } from "@datapath/contracts";
import { ResourceWorker, resourceWorkerProps } from "./resource-worker-view";

export { GraphqlResourceIdsContext, ResourceScopeContext } from "./graphql-resource-ids";
export function ResourceRenderer({resource}: {resource: CompiledResource}) {
  if (resource.ui === undefined) {
    return <div className="dp-status">This resource has no UI</div>;
  }
  const parsed = resourceWorkerProps.safeParse(resource.ui);
  if (!parsed.success) return <div className="dp-error" role="alert">Invalid resource interface</div>;
  return <ResourceWorker key={resource.id} props={parsed.data} resourceId={resource.id}
    formTypes={resource.workerFormTypes} queryFields={resource.workerQueryFields}/>;
}
