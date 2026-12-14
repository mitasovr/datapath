import { useEffect, useRef, useState } from "react";
import { z } from "zod";
import { startResourceWorker } from "./resource-worker";

export const resourceWorkerProps = z.object({
  source: z.string().max(800_000),
  message: z.json(),
}).strict();

export function ResourceWorker({ props }: { props: z.infer<typeof resourceWorkerProps> }) {
  const channel = useRef<ReturnType<typeof startResourceWorker> | null>(null);
  const [reply, setReply] = useState<unknown>();
  const [error, setError] = useState("");
  useEffect(() => {
    setReply(undefined);
    setError("");
    try {
      const connection = startResourceWorker(props.source, setReply, setError);
      channel.current = connection;
      return () => {
        channel.current = null;
        connection.close();
      };
    } catch {
      setError("Resource worker could not start");
      return undefined;
    }
  }, [props.source]);

  return <section>
    {error ? <p role="alert">{error}</p> : <>
      <button type="button" onClick={() => channel.current?.postMessage(props.message)}>Send message</button>
      {reply !== undefined && <pre>{JSON.stringify(reply)}</pre>}
    </>}
  </section>;
}
