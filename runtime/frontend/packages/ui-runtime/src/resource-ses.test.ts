import { expect, test } from "vitest";
import { execFileSync } from "node:child_process";
import { bundleWorker } from "../../../apps/web/bundle-worker";

test("runs the bundled DOM and resource in a locked compartment", async () => {
  // Lockdown is irreversible. Exercise it outside the test runner.
  const source = `
      if (typeof globalThis.self !== "undefined" ||
          typeof globalThis.postMessage !== "undefined" ||
          typeof globalThis.indexedDB !== "undefined" ||
          typeof globalThis.BroadcastChannel !== "undefined" ||
          typeof globalThis.process !== "undefined" ||
          document.defaultView.global !== globalThis ||
          window.global !== globalThis || !Object.isFrozen(Object.prototype)) {
        throw Error("Resource outside locked compartment");
      }
  `;
  const worker = await bundleWorker();
  const script = `
    globalThis.self = globalThis;
    globalThis.indexedDB = {};
    globalThis.postMessage = () => {};
    globalThis.addEventListener = () => {};
    const workerEntry = eval(${JSON.stringify(worker + "\nworkerEntry")});
    workerEntry.run(${JSON.stringify(source)}, async () => {}, async () => {})
      .then(() => console.log("isolated")).catch(e => {console.error(e);process.exitCode=1});
  `;
  const output = execFileSync(process.execPath, ["-"], { input: script, encoding: "utf8" });
  expect(output).toContain("isolated");
});

test("hydrates location before user code and ignores queued snapshots older than startup", async () => {
  const worker = await bundleWorker();
  const source = `
    if (window.datapath?.resources !== undefined) throw Error("Worker received the project catalog");
    if (window.resourcePath !== "/") throw Error("missing root path");
    if (location !== window.location || location.search !== "?initial") throw Error("missing initial location");
    const result = document.createElement("p");
    result.textContent = location.href;
    document.body.append(result);
    window.addEventListener("popstate", () => { result.textContent = location.href; });
    location.search = "?changed";
    location.replace("#test");
    try { location.href = "/sibling"; } catch {}
    try { history.pushState(null, "", "/main/api/private"); } catch {}
    if (location.href !== "https://example.test/main?changed#test") throw Error("scope mismatch");
  `;
  const script = `
    globalThis.self = globalThis;
    globalThis.postMessage = globalThis.addEventListener = () => {};
    const entry = eval(${JSON.stringify(worker + "\nworkerEntry")});
    const writes = [], mutations = [];
    const bridge = {
      prefix: "main",
      catalog: JSON.stringify([{id:"main", label:"Main", prefix:"main"}]),
      async read() { return { href: "https://example.test/main?initial", version: 3 }; },
      async write(...args) { writes.push(args); }
    };
    entry.run(${JSON.stringify(source)}, async records => mutations.push(records), async () => {}, bridge)
      .then(send => {
        send({href: "https://example.test/main?stale", version: 2});
        send({href: "https://example.test/main?fresh", version: 4});
        setTimeout(() => console.log(JSON.stringify({writes, mutations})), 50);
      }).catch(e => { console.error(e); process.exitCode = 1; });
  `;
  const output = execFileSync(process.execPath, ["-"], { input: script, encoding: "utf8" });
  expect(output).toContain("?fresh");
  expect(output).not.toContain("?stale");
  expect(output).toContain('"push",3');
  expect(output).toContain('"replace",3');
  expect(output).not.toContain("/sibling");
  expect(output).not.toContain("/main/api/private");
});
