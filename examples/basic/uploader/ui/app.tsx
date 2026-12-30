import React from "react";
import {createRoot} from "react-dom/client";
import {Uploader, type Selection} from "./Uploader";
import "./upload.css";

declare global {
  interface Window {
    uploadFile(type:string, field:string, key:string):Promise<Response>;
  }
}

async function submit(file: Selection) {
  const host = window;
  const response = await host.uploadFile("uploader_file","file",file.key);
  const result = await response.json();
  if (!response.ok || !result || typeof result !== "object") {
    throw new Error(result?.error ?? result?.errors?.[0]?.message ?? "Could not upload this file.");
  }
}

createRoot(document.body).render(<Uploader submit={submit}/>);
