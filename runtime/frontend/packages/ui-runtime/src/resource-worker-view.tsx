import { mountResourceRoot } from "./resource-worker-styles";
import { useEffect, useRef, useState } from "react";
import { z } from "zod";
import { connectResourceDOM } from "./resource-worker-dom";
import { startResourceWorker } from "./resource-worker";

export const resourceWorkerProps = z.object({
  styles: z.string().max(800_000).optional(),
  source: z.string().max(800_000),
}).strict();

export function ResourceWorker({ props }: { props: z.infer<typeof resourceWorkerProps> }) {
  const container = useRef<HTMLElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const host = container.current!;
    setError("");
    try {
      const root = mountResourceRoot(host, props.styles);
      const dom = connectResourceDOM(root, (event) => connection.dispatch(event));
      const connection = startResourceWorker(props.source, dom.update, (message) => {
        dom.close();
        setError(message);
      });
      return () => {
        connection.close();
        dom.close();
      };
    } catch {
      setError("Resource worker could not start");
      return undefined;
    }
  }, [props.source, props.styles]);

  return <><section ref={container} />{error && <p role="alert">{error}</p>}</>;
}
