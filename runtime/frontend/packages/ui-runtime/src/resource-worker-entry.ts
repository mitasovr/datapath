import "ses";

lockdown();

const worker = self as unknown as {
  postMessage(message: unknown): void;
  onmessage: ((event: MessageEvent) => void) | null;
  close(): void;
};
let initialized = false;
let receive: ((message: unknown) => void) | undefined;

worker.onmessage = ({ data }) => {
  try {
    if (initialized) {
      receive?.(harden(data.message));
      return;
    }
    initialized = true;
    if (typeof data?.source !== "string" || data.source.length > 800_000) throw new Error();
    const compartment = new Compartment();
    const emit = harden((message: string) => {
      if (typeof message !== "string" || message.length > 100_000) throw new Error();
      worker.postMessage({ message });
    });
    const onMessage = harden((handler: typeof receive) => {
      if (typeof handler !== "function") throw new Error();
      receive = handler;
    });
    const makePostMessage = compartment.evaluate(
      "(emit) => { const stringify = JSON.stringify; return (message) => emit(stringify(message)); }",
    );
    Object.defineProperties(compartment.globalThis, {
      postMessage: { value: harden(makePostMessage(emit)) },
      onMessage: { value: onMessage },
    });
    compartment.evaluate(data.source);
  } catch {
    worker.postMessage({ error: true });
    worker.close();
  }
};
