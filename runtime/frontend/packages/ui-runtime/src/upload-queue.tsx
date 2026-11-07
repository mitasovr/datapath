import React, { useEffect, useState } from "react";

type Upload = {
  jobId: string;
  name: string;
  stage: string;
  state?: string;
  createdAt?: number;
};

type ExtractedTable = {
  name: string;
  columns: string[];
  rows: (string | number | boolean | null)[][];
  locations?: (string | null)[][];
  totalRows: number;
};

type Result<T> = { value?: T; error?: string };

async function readQueue<T>(resourceId: string, signal: AbortSignal, jobId?: string): Promise<T> {
  const parameters = new URLSearchParams({ resourceId });
  if (jobId) parameters.set("jobId", jobId);
  const response = await fetch(`/api/processing/uploads?${parameters}`, { signal });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

function useQueueRequest<T>(resourceId: string, revision: number, jobId?: string) {
  const [result, setResult] = useState<Result<T>>({});
  useEffect(() => {
    const controller = new AbortController();
    setResult({});
    readQueue<T>(resourceId, controller.signal, jobId).then(
      (value) => { if (!controller.signal.aborted) setResult({ value }); },
      (error: Error) => { if (!controller.signal.aborted) setResult({ error: error.message }); },
    );
    return () => controller.abort();
  }, [resourceId, revision, jobId]);
  return result;
}

function Extraction({ resourceId, upload, revision }: { resourceId: string; upload: Upload; revision: number }) {
  const { value, error } = useQueueRequest<{ tables: ExtractedTable[] }>(resourceId, revision, upload.jobId);
  return (
    <section aria-label="Extracted data">
      <h3>{upload.name}</h3>
      {error && <p role="alert">{error}</p>}
      {!error && !value && <p role="status">Loading extracted data…</p>}
      {value?.tables.length === 0 && <p>No extracted tables are available for this upload.</p>}
      {value?.tables.map((table, index) => (
        <div key={index} style={{ overflowX: "auto" }}>
          <table>
            <caption>{table.name} · Showing {table.rows.length} of {table.totalRows} rows</caption>
            <thead><tr>{table.columns.map((name, column) => <th key={column} scope="col">{name}</th>)}</tr></thead>
            <tbody>{table.rows.map((row, rowIndex) => (
              <tr key={rowIndex}>{row.map((cell, column) => (
                <td key={column} title={table.locations?.[rowIndex]?.[column] ?? undefined}>
                  {cell === null ? "" : String(cell)}
                </td>
              ))}</tr>
            ))}</tbody>
          </table>
        </div>
      ))}
    </section>
  );
}

export function UploadQueue({ props }: { props: { resourceId: string } }) {
  const [revision, setRevision] = useState(0);
  const [selectedId, setSelectedId] = useState<string>();
  const { value, error } = useQueueRequest<{ items: Upload[] }>(props.resourceId, revision);
  const selected = value?.items.find((item) => item.jobId === selectedId);
  return (
    <section aria-label="Upload queue">
      <h2>Upload queue</h2>
      <button type="button" onClick={() => setRevision((current) => current + 1)}>Refresh</button>
      {error && <p role="alert">{error}</p>}
      {!error && !value && <p role="status">Loading uploads…</p>}
      {value?.items.length === 0 && <p>No uploads yet.</p>}
      {!!value?.items.length && (
        <table>
          <thead><tr><th scope="col">File</th><th scope="col">Status</th><th scope="col">Uploaded</th></tr></thead>
          <tbody>{value.items.map((item) => (
            <tr key={item.jobId}>
              <td><button type="button" aria-pressed={selectedId === item.jobId} onClick={() => setSelectedId(item.jobId)}>{item.name}</button></td>
              <td>{(item.state === "cancelled" || item.state === "failed" ? item.state : item.stage).replaceAll("_", " ")}</td>
              <td>{item.createdAt === undefined ? "" : new Date(item.createdAt).toLocaleString()}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      {selected && <Extraction key={selected.jobId} resourceId={props.resourceId} upload={selected} revision={revision} />}
    </section>
  );
}
