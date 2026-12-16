import { ThreadMessagePort } from "@quilted/threads";
import { expect, it, vi } from "vitest";
import { startResourceWorker } from "./resource-worker";

it("keeps Threads callbacks bound to each worker", async () => {
  const workers: MessagePort[] = [];
  class FakeWorker {
    constructor() {
      const { port1, port2 } = new MessageChannel();
      workers.push(port2);
      ThreadMessagePort.export(port2, {
        async run(source: string, update: (data: unknown) => Promise<void>) {
          await update({ reply: () => source });
        },
      });
      port1.start();
      port2.start();
      return Object.assign(port1, { terminate: () => port1.close() });
    }
  }
  vi.stubGlobal("Worker", FakeWorker);
  const receiveA = vi.fn();
  const receiveB = vi.fn();
  const a = startResourceWorker("A", receiveA, vi.fn());
  const b = startResourceWorker("B", receiveB, vi.fn());
  try {
    await vi.waitFor(() => expect(receiveA).toHaveBeenCalledOnce());
    await vi.waitFor(() => expect(receiveB).toHaveBeenCalledOnce());
    expect(await receiveA.mock.calls[0][0].reply()).toBe("A");
    a.close();
    expect(await receiveB.mock.calls[0][0].reply()).toBe("B");
  } finally {
    a.close();
    b.close();
    workers.forEach((port) => port.close());
    vi.unstubAllGlobals();
  }
});
