import { ThreadWebWorker } from "@quilted/threads";
import type { run, ResourceEvent } from "./resource-worker-entry";

export function startResourceWorker(
  source: string,
  update: (message: unknown) => void,
  onError: (message: string) => void,
) {
  const worker = new Worker("/assets/resource-worker-entry.js");
  const thread = ThreadWebWorker.from<{ run: typeof run }>(worker);
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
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
  }).catch(fail);

  function dispatch(event: ResourceEvent) {
    void ready.then((send) => {
      if (!closed && send) return send(event);
    }).catch(fail);
  }

  return { close, dispatch };
}
