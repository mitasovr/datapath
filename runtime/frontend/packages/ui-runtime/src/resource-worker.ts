export function startResourceWorker(
  source: string,
  onMessage: (message: unknown) => void,
  onError: (message: string) => void,
) {
  const worker = new Worker("/assets/resource-worker-entry.js");
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
    worker.terminate();
  }

  function fail() {
    if (closed) return;
    close();
    onError("Resource worker failed");
  }

  worker.onerror = fail;
  worker.onmessageerror = fail;
  worker.onmessage = ({ data }) => {
    if (closed) return;
    if (typeof data?.message !== "string" || data.message.length > 100_000) {
      fail();
      return;
    }
    let message: unknown;
    try {
      message = JSON.parse(data.message);
    } catch {
      fail();
      return;
    }
    onMessage(message);
  };

  worker.postMessage({ source });
  return {
    postMessage(message: unknown) {
      if (!closed) worker.postMessage({ message });
    },
    close,
  };
}
