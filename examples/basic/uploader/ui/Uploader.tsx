import React, { useRef, useState } from "react";

export interface Selection {name:string; key:string}

export function Uploader({submit}: {submit: (file: Selection) => Promise<void>}) {
  const [file, setFile] = useState<Selection>();
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [revision, reset] = useState(0);
  const busy = useRef(false);
  const [pending, setPending] = useState(false);

  async function upload() {
    if (busy.current) return;
    if (!file) return setError("Choose a file first.");
    busy.current = true;
    setPending(true);
    setError("");
    try {
      await submit(file);
      setSaved(file.name);
      setFile(undefined);
      reset(n => n + 1);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      busy.current = false;
      setPending(false);
    }
  }

  return <main className="upload">
    <section role="form" aria-label="Upload a file">
      <h1>File upload</h1>
      <p>CSV, TSV, XLS, XLSX or PDF</p>
      <input className={pending ? "pending" : ""} key={revision} aria-label="File" type="file" accept=".csv,.tsv,.xls,.xlsx,.pdf"
        onChange={event => {
          setSaved("");
          setError("");
          setFile(event.currentTarget.files?.[0] as unknown as Selection | undefined);
        }}/>
      <button type="button" onClick={upload}>{pending ? "Uploading…" : "Upload"}</button>
      {error && <p role="alert">{error}</p>}
      {saved && <p role="status">Uploaded {saved}</p>}
    </section>
  </main>;
}
