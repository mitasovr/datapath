import { resourceLinkURL } from "./resource-location";
import { GraphqlResourceIdsContext, ResourceScopeContext } from "./graphql-resource-ids";
import { mountResourceRoot } from "./resource-worker-styles";
import { useContext, useEffect, useRef, useState } from "react";
import { z } from "zod";
import { connectResourceDOM } from "./resource-worker-dom";
import { startResourceWorker } from "./resource-worker";

export const resourceWorkerProps = z.object({
  styles: z.string().max(800_000).optional(),
  source: z.string().max(800_000),
}).strict();

export function ResourceWorker({ props, resourceId, formTypes, queryFields }: {
  resourceId?: string;
  queryFields?: readonly string[];
  formTypes?: readonly string[];
  props: z.infer<typeof resourceWorkerProps>;
}) {
  const scope = useContext(ResourceScopeContext);
  const prefix = scope && scope.id === resourceId ? scope.prefix : undefined;
  const routes = scope?.routes;
  const owners = useContext(GraphqlResourceIdsContext);
  const container = useRef<HTMLElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const host = container.current!;
    setError("");
    try {
      const root = mountResourceRoot(host, props.styles);
      const dom = connectResourceDOM(root, (event) => connection.dispatch(event),
        href => prefix !== undefined ? resourceLinkURL(href, window.location.href, prefix, routes) : undefined,
        Boolean(formTypes?.length));
      const entries = Object.entries(owners ?? {});
      const prefixes = entries.filter(([prefix, owner]) =>
        owner.id === resourceId && !entries.some(([other, candidate]) =>
          candidate.id !== resourceId && (other.startsWith(prefix) || prefix.startsWith(other))
        )
      ).map(([prefix]) => prefix);
      const connection = startResourceWorker(props.source, dom.update, (message) => {
        dom.close();
        setError(message);
      }, prefixes, formTypes, prefix, queryFields, dom.file,
        routes && prefix === routes.base ? routes.dependencies : []);
      return () => {
        connection.close();
        dom.close();
      };
    } catch {
      setError("Resource worker could not start");
      return undefined;
    }
  }, [props.source, props.styles, owners, resourceId, formTypes, queryFields, prefix, routes]);

  return <><section ref={container} />{error && <p role="alert">{error}</p>}</>;
}
