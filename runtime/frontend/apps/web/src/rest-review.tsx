import React, { useEffect, useRef, useState } from "react";

export type Connection = {
  resource: string; name: string; schema: string; revision?: string; domain: string; active?: boolean;
  secretLabel?: string; spec: { tables: Record<string, {
    list: { path: string; filters?: Record<string, unknown>; pagination?: unknown };
    get?: {path: string};
  }> };
};
type Preview = {ticket: string; request: string};
type Exchange = Preview & {ok: boolean; response: string};
type Props = {
  connection: Connection;
  preview: (domain: string, secret: string) => Promise<Preview>;
  testRequest: (ticket: string) => Promise<Exchange>;
  activate: (ticket: string) => Promise<void>;
  cancel?: (ticket:string) => void;
  close: () => void;
};

export function RestReview({connection, preview, testRequest, activate, cancel, close}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [domain, setDomain] = useState(connection.domain);
  const [secret, setSecret] = useState("");
  const [review, setReview] = useState<Preview>();
  const [exchange, setExchange] = useState<Exchange>();
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  function clear() {
    setReview(undefined); setExchange(undefined); setApproved(false); setError("");
  }
  function discard() {
    const ticket=review?.ticket ?? exchange?.ticket;
    if (ticket) cancel?.(ticket);
    clear();
  }
  function dismiss() { discard(); close(); }
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    clear();
    try { await action(); }
    catch { setError("Request failed. Verify the public domain and settings, then preview again."); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="dp-external dp-connection dp-rest" aria-labelledby="rest-title"
    onCancel={event => {event.preventDefault(); if (!busy) dismiss();}}>
    <h2 id="rest-title">Connect to a REST API</h2>
    <p>{connection.resource} / {connection.name} → {connection.schema}</p>
    <fieldset disabled={busy}>
      <label>Domain<input value={domain} autoComplete="off" spellCheck={false} dir="ltr"
        onChange={e => {discard(); setDomain(e.currentTarget.value);}} /></label>
      {connection.secretLabel && <label>{connection.secretLabel}<input type="password" autoComplete="off"
        value={secret} onChange={e => { discard(); setSecret(e.currentTarget.value); }} /></label>}
    </fieldset>
    <h3>Data sent to this domain</h3>
    {connection.secretLabel && <p>Every request includes the credential in a header.</p>}
    {Object.entries(connection.spec.tables).map(([name, {list, get}]) => <section key={name}>
      <code>GET {list.path}</code>
      {get && <p>GET {get.path} includes the selected record ID.</p>}
      {list.filters && <p>SQL filter values may be sent for {Object.keys(list.filters).join(", ")}.</p>}
      {list.pagination != null && <p>Additional requests may send page numbers or cursors.</p>}
    </section>)}
    <details><summary>Connector definition</summary><pre>{JSON.stringify(connection.spec, null, 2)}</pre></details>
    {(review || exchange) && <section>
      <h3>Request to https://{domain}</h3>
      <pre>{(review ?? exchange)?.request}</pre>
    </section>}
    {review && <p>Allow one real request to test these settings. This does not enable SQL access.</p>}
    {exchange && <section>
      <h3>HTTP response</h3>
      <pre>{exchange.response}</pre>
      {exchange.ok ? <>
        <p>Test passed for this request. Other operations have not been tested.</p>
        <label><input type="checkbox" checked={approved} onChange={e => setApproved(e.currentTarget.checked)} />
          Allow {connection.resource} to send the listed data to https://{domain} during queries</label>
      </> : <p role="alert">Check failed. Verify the status and response format.</p>}
    </section>}
    {error && <p role="alert">{error}</p>}
    <footer>
      <button disabled={busy} onClick={dismiss}>Cancel</button>
      {busy ? <span role="status">Please wait…</span> : review ?
        <button type="submit" onClick={() => run(async () => setExchange(await testRequest(review.ticket)))}>Allow one request</button>
        : exchange?.ok ? <button type="submit" disabled={!approved}
          onClick={() => run(() => activate(exchange.ticket))}>Activate</button>
        : <button type="submit" disabled={!domain || (!!connection.secretLabel && !secret)}
          onClick={() => run(async () => setReview(await preview(domain, secret)))}>Preview request</button>}
    </footer>
  </dialog>;
}
