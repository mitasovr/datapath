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

export function ResourceWorker({ props, resourceId, formTypes }: {
  resourceId?: string;
  formTypes?: readonly string[];
  props: z.infer<typeof resourceWorkerProps>;
}) {
  const scope = useContext(ResourceScopeContext);
  const prefix = scope && scope.id === resourceId ? scope.prefix : undefined;
  const linkPrefixes = scope?.linkPrefixes;
  const owners = useContext(GraphqlResourceIdsContext);
  const container = useRef<HTMLElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const host = container.current!;
    setError("");
    try {
      const root = mountResourceRoot(host, props.styles);
      const dom = connectResourceDOM(root, (event) => connection.dispatch(event),
        href => prefix && linkPrefixes ? resourceLinkURL(href, window.location.href, prefix, linkPrefixes) : undefined);
      const entries = Object.entries(owners ?? {});
      const prefixes = entries.filter(([prefix, owner]) =>
        owner.id === resourceId && !entries.some(([other, candidate]) =>
          candidate.id !== resourceId && (other.startsWith(prefix) || prefix.startsWith(other))
        )
      ).map(([prefix]) => prefix);
      const connection = startResourceWorker(props.source, dom.update, (message) => {
        dom.close();
        setError(message);
      }, prefixes, formTypes, prefix);
      return () => {
        connection.close();
        dom.close();
      };
    } catch {
      setError("Resource worker could not start");
      return undefined;
    }
  }, [props.source, props.styles, owners, resourceId, formTypes, prefix, linkPrefixes]);

  return <><section ref={container} />{error && <p role="alert">{error}</p>}</>;
}
