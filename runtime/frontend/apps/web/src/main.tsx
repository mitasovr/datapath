import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ResourceRenderer } from "@datapath/ui-runtime";
import type { CompiledResource } from "@datapath/contracts";
import "./styles.css";

interface RuntimeIndex {
  defaultResource: string;
  resources: Array<{ id: string; file: string }>;
}

function RuntimeApplication() {
  const [resource, setResource] = useState<CompiledResource>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      const indexResponse = await fetch("/runtime/index.json", {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!indexResponse.ok) throw new Error(`Runtime index returned ${indexResponse.status}`);
      const index = await indexResponse.json() as RuntimeIndex;
      const requested = new URLSearchParams(window.location.search).get("resource");
      const selected = requested ?? index.defaultResource;
      const entry = index.resources.find((candidate) => candidate.id === selected);
      if (!entry) throw new Error(`Unknown runtime resource: ${selected}`);
      const resourceResponse = await fetch(`/runtime/${entry.file}`, {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!resourceResponse.ok) throw new Error(`Resource config returned ${resourceResponse.status}`);
      setResource(await resourceResponse.json() as CompiledResource);
    }
    load().catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    });
    return () => controller.abort();
  }, []);

  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!resource) return <div className="dp-status">Loading runtime configuration…</div>;
  return <ResourceRenderer resource={resource} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RuntimeApplication />
  </StrictMode>,
);
