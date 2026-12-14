import { expect, it, vi } from "vitest";
import { startResourceWorker } from "./resource-worker";

it("keeps bidirectional messages bound to each worker", () => {
  const receiveA = vi.fn();
  const receiveB = vi.fn();
  const workers: FakeWorker[] = [];
  class FakeWorker {
    onmessage?: (event: { data: unknown }) => void;
    postMessage = vi.fn();
    terminate = vi.fn();
    constructor() { workers.push(this); }
  }
  vi.stubGlobal("Worker", FakeWorker);
  try {
    const a = startResourceWorker("script A", receiveA, vi.fn());
    const b = startResourceWorker("script B", receiveB, vi.fn());
    a.postMessage("only A");
    b.postMessage("only B");
    expect(workers[0]?.postMessage.mock.calls).toEqual([[{ source: "script A" }], [{ message: "only A" }]]);
    expect(workers[1]?.postMessage.mock.calls).toEqual([[{ source: "script B" }], [{ message: "only B" }]]);
    workers[0]?.onmessage?.({ data: { message: '"A reply"' } });
    expect(receiveA).toHaveBeenCalledWith("A reply");
    expect(receiveB).not.toHaveBeenCalled();
    a.close();
    workers[0]?.onmessage?.({ data: { message: '"late"' } });
    workers[1]?.onmessage?.({ data: { message: '"B reply"' } });
    expect(receiveA).toHaveBeenCalledTimes(1);
    expect(receiveB).toHaveBeenCalledWith("B reply");
    expect(workers[0]?.terminate).toHaveBeenCalledOnce();
    expect(workers[1]?.terminate).not.toHaveBeenCalled();
    b.close();
  } finally {
    vi.unstubAllGlobals();
  }
});
