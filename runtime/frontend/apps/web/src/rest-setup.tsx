import {runtimePath} from "@datapath/ui-runtime";
import React, { useEffect, useState } from "react";
import { RestReview, type Connection } from "./rest-review";

class SetupError extends Error {}

function describeFailure(error: unknown) {
  if (error instanceof SetupError) return error.message;
  if (error instanceof Error && error.name === "TimeoutError") return "The settings request timed out.";
  return "Could not reach the settings service.";
}

async function post(resource: string, action: string, values: object = {}, signal?: AbortSignal) {
  const response = await fetch(runtimePath("/api/rest-connections"), {
    method: "POST", cache: "no-store", mode: "same-origin", credentials: "same-origin", redirect: "error", signal,
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({resource, action, ...values}),
  });
  if (!response.ok) {
    const hint = response.status === 401
      ? "Sign in to Datapath through the proxy, then retry."
      : response.status === 403
      ? "Access denied. Check your access to connection settings."
      : response.status === 404 || response.status === 405
      ? "Open this page through the Datapath gateway."
      : response.status === 429 ? "The settings service is busy."
      : response.status >= 500 ? "The settings service is unavailable."
      : "The settings request was rejected.";
    throw new SetupError(`HTTP ${response.status}. ${hint}`);
  }
  try {
    return await response.json();
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new SetupError("Unexpected response. Open this page through the Datapath gateway.");
  }
}

/** The host keeps setup capabilities and reply bodies out of the resource's worker. */
export function RestSetup({resource, refresh}: {resource: string; refresh: () => void}) {
  const [connections,setConnections] = useState<Connection[]>([]);
  const [selected,setSelected] = useState<Connection>();
  const [failure,setFailure] = useState("");
  const [loading,setLoading] = useState(true);
  const [attempt,retry] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => {
      controller.abort();
      setFailure("The settings request timed out.");
      setLoading(false);
    }, 10000);
    setLoading(true);
    setFailure("");
    post(resource, "list", {}, controller.signal).then(result => {
      if (!Array.isArray(result?.connections) || !result.connections.length) {
        throw new SetupError("Unexpected connection list. Reload the page to check for resource changes.");
      }
      if (!controller.signal.aborted) setConnections(result.connections);
    }).catch(error => {
      if (!controller.signal.aborted) setFailure(describeFailure(error));
    }).finally(() => {
      window.clearTimeout(timeout);
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [resource,attempt]);

  async function revoke(c: Connection) {
    try {
      await post(resource, "revoke", {name:c.name, revision:c.revision});
      refresh();
    } catch (error) {
      setFailure("Could not confirm revocation. " + describeFailure(error));
    }
  }
  if (loading) return <aside className="dp-rest-bar" role="status">
    {attempt > 1 ? "Retrying connection settings…" : "Loading connection settings…"}
  </aside>;
  if (failure) return <aside className="dp-rest-bar" role="alert">
    {failure} {attempt > 1 && `Attempt ${attempt}. `}
    <button onClick={() => retry(n => n+1)}>Retry</button>
  </aside>;
  const ref = selected && {name:selected.name, revision:selected.revision};
  return <aside className="dp-rest-bar" aria-label="REST connections">
    {connections.map(c => <div key={c.name}>
      <strong>{c.active ? "Connected" : "Setup required"}</strong>
      <span>{c.active ? c.domain : c.schema}</span>
      {c.active ? <button onClick={() => revoke(c)}>Revoke {c.name}</button> :
        <button onClick={() => setSelected(c)}>Connect {c.name}</button>}
    </div>)}
    {selected && <RestReview connection={selected} close={() => setSelected(undefined)}
      preview={(domain,secret) => post(resource,"preview",{...ref,domain,secret})}
      cancel={ticket => { void post(resource,"cancel",{...ref,ticket}).catch(() => undefined); }}
      testRequest={ticket => post(resource,"test",{...ref,ticket})}
      activate={async ticket => {await post(resource,"activate",{...ref,ticket}); refresh();}}/>}
  </aside>;
}
