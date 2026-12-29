import { GraphqlResourceIdsContext, ResourceScopeContext } from "./graphql-resource-ids";
import { useContext, useEffect, useRef, useState } from "react";
import type { z } from "zod";
import { mountResourceSession, resourceWorkerProps } from "./resource-session";

export { resourceWorkerProps };

export function ResourceWorker({ props, resourceId, formTypes, queryFields }: {
  resourceId: string;
  queryFields?: readonly string[];
  formTypes?: readonly string[];
  props: z.infer<typeof resourceWorkerProps>;
}) {
  const scope = useContext(ResourceScopeContext);
  const prefix = scope && scope.id === resourceId ? scope.prefix : undefined;
  const {routes, slotRegistry, resources} = scope ?? {};
  const owners = useContext(GraphqlResourceIdsContext);
  const container = useRef<HTMLElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    try {
      return mountResourceSession(container.current!, {
        id:resourceId, ui:props, workerFormTypes:formTypes, workerQueryFields:queryFields, queries:{},
      }, {owners, prefix, routes, slotRegistry, resources, onError:setError});
    } catch {
      setError("Resource worker could not start");
      return undefined;
    }
  }, [props.source, props.styles, owners, resourceId, formTypes, queryFields, prefix, routes, slotRegistry, resources]);

  return <><section ref={container} />{error && <p role="alert">{error}</p>}</>;
}
