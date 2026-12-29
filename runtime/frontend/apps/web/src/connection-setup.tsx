import {runtimePath} from "@datapath/ui-runtime";
import { useState, useEffect } from "react";
import type { Prompt } from "./connection";

type FormComponent = typeof import("./connection").ConnectionForm;

export function ConnectionSetup() {
  const [active, setActive] = useState<{prompt: Prompt; url: string; ConnectionForm: FormComponent}>();
  useEffect(() => {
    if (!["localhost", "127.0.0.1"].includes(location.hostname)) return;
    const controller = new AbortController();
    const {signal} = controller;
    let timer: number;
    let endpoint: string | undefined;
    let after: string | null = null;
    let wakePending = false;
    function wake() {
      if (!endpoint) {
        wakePending = true;
        return;
      }
      void post(endpoint, {wake:true}, signal).catch(() => undefined);
    }
    async function subscribe() {
      try {
        const port = await (await fetch(runtimePath("/runtime/connection-port.json"), {cache:"no-store", signal})).json();
        if (!Number.isInteger(port) || port < 1 || port > 65535) return;
        const url = "http://127.0.0.1:" + port + runtimePath("/setup");
        endpoint = url;
        if (wakePending) {
          wakePending = false;
          wake();
        }
        while (!signal.aborted) {
          const prompt: Prompt | null = await post(url, {after}, signal);
          if (signal.aborted) return;
          after = prompt?.id ?? null;
          if (prompt) {
            // Load only for pending setup, without delaying the first dialog behind Suspense.
            const { ConnectionForm } = await import("./connection");
            if (!signal.aborted) setActive(old => old?.prompt.id === prompt.id ? old : {prompt, url, ConnectionForm});
          } else {
            setActive(undefined);
          }
        }
      } catch { /* Rediscover the endpoint after a worker restart. */ }
      finally {
        endpoint = undefined;
        if (!signal.aborted) timer = window.setTimeout(subscribe, 2500);
      }
    }
    window.addEventListener("datapath:form-accepted", wake);
    void subscribe();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener("datapath:form-accepted", wake);
    };
  }, []);
  if (!active) return null;
  const {prompt, url, ConnectionForm} = active;
  return <ConnectionForm key={prompt.id} prompt={prompt} answer={async (params) => {
    await post(url, {id:prompt.id, params});
    setActive(old => old?.prompt.id === prompt.id ? undefined : old);
  }}/>;
}

async function post(url: string, body: object, signal?: AbortSignal) {
  const response = await fetch(url, {method:"POST", signal, headers:{"Content-Type":"application/json"},
    redirect:"error", credentials:"omit", body:JSON.stringify(body)});
  if (!response.ok) throw response.status;
  return response.json();
}
