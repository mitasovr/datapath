import { resourceRequest } from "./resource-fetch";
import { ThreadWebWorker } from "@quilted/threads";
import type { run, ResourceEvent } from "./resource-worker-entry";

export function startResourceWorker(
  source: string,
  update: (message: unknown) => void,
  onError: (message: string) => void,
  prefixes: readonly string[] = [],
  formTypes: readonly string[] = [],
) {
  const worker = new Worker("/assets/resource-worker-entry.js");
  const thread = ThreadWebWorker.from<{ run: typeof run }>(worker);
  const controller = new AbortController();
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
    controller.abort();
    thread.close();
    worker.terminate();
  }

  function fail() {
    if (closed) return;
    close();
    onError("Resource worker failed");
  }

  worker.onerror = fail;
  worker.onmessageerror = fail;
  const ready = thread.imports.run(source, async (records) => {
    if (closed) return;
    try {
      update(records);
    } catch {
      fail();
    }
  }, resourceRequest(prefixes, controller.signal, formTypes)).catch(fail);

  function dispatch(event: ResourceEvent) {
    void ready.then((send) => {
      if (!closed && send) return send(event);
    }).catch(fail);
  }

  return { close, dispatch };
}
