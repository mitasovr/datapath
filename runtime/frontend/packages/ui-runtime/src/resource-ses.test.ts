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
