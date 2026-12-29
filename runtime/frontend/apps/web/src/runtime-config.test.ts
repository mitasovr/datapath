import { afterEach, expect, test, vi } from "vitest";
import { watchRuntimeConfiguration } from "./runtime-config.js";

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

test("polls revision, commits complete generations only, retries failures and stops on cleanup", async () => {
  vi.useFakeTimers();
  let revision = "one";
  let fail = false;
  const onConfig = vi.fn();
  const onError = vi.fn();
  const fetcher = vi.fn(async (url: string) => {
    if (url.endsWith("revision.json")) return { ok: true, status: 200, json: async () => ({ revision, index: `snapshots/${revision}/index.json` }) };
    if (url.endsWith("index.json")) return { ok: true, json: async () => ({ defaultResource: "main", resources: [{ id: "main", file: `snapshots/${revision}/main.json` }] }) };
    if (fail) throw Error("temporary failure");
    return { ok: true, json: async () => ({ id: "main", revision }) };
  });
  vi.stubGlobal("fetch", fetcher);
  const stop = watchRuntimeConfiguration(onConfig, onError, 1000);
  await vi.advanceTimersByTimeAsync(0);
  expect(onConfig).toHaveBeenCalledTimes(1);
  expect(onConfig.mock.calls[0]![0].resources.main.revision).toBe("one");
  await vi.advanceTimersByTimeAsync(1000);
  expect(onConfig).toHaveBeenCalledTimes(1);
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("main.json"))).toHaveLength(1);
  revision = "two";
  fail = true;
  await vi.advanceTimersByTimeAsync(1000);
  expect(onConfig).toHaveBeenCalledTimes(1);
  expect(onError).toHaveBeenCalledWith(expect.any(Error), true);
  fail = false;
  await vi.advanceTimersByTimeAsync(1000);
  expect(onConfig).toHaveBeenCalledTimes(2);
  expect(onConfig.mock.calls[1]![0].resources.main.revision).toBe("two");
  stop();
  const calls = fetcher.mock.calls.length;
  await vi.advanceTimersByTimeAsync(3000);
  expect(fetcher).toHaveBeenCalledTimes(calls);
});

test("supports the legacy index until a revision manifest becomes available", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("revision.json")
    ? { ok: false, status: 404 }
    : { ok: true, json: async () => ({ defaultResource: "main", resources: [{id:"main",file:"resources/main.json"}], id:"main" }) }));
  const onConfig = vi.fn();
  const stop = watchRuntimeConfiguration(onConfig, vi.fn());
  await vi.advanceTimersByTimeAsync(0);
  expect(onConfig).toHaveBeenCalledOnce();
  stop();
});

test("loads one configuration without polling by default", async () => {
  vi.useFakeTimers();
  const fetcher = vi.fn(async (url: string) => ({
    ok: true,
    json: async () => url.endsWith("revision.json")
      ? { revision: "one", index: "snapshots/one/index.json" }
      : { defaultResource: "main", resources: [{id:"main",file:"resources/main.json"}], id:"main" },
  }));
  vi.stubGlobal("fetch", fetcher);
  const onConfig = vi.fn();
  const stop = watchRuntimeConfiguration(onConfig, vi.fn());

  await vi.advanceTimersByTimeAsync(5000);

  expect(onConfig).toHaveBeenCalledOnce();
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
    "/runtime/revision.json",
    "/runtime/snapshots/one/index.json",
    "/runtime/resources/main.json",
  ]);
  stop();
});
