import { build } from "esbuild";
import { fileURLToPath } from "node:url";

export async function bundleWorker() {
  const options = {
    absWorkingDir: fileURLToPath(new URL("../../packages/ui-runtime/src/", import.meta.url)),
    bundle: true, format: "iife", write: false, minify: true,
  } as const;
  const dom = await build({
    ...options, entryPoints: ["resource-dom-environment.ts"], globalName: "resourceDOM",
  });
  // Escape Happy DOM's HTML comment delimiters in regex and template literals
  // so SES can parse the library without weakening its source checks.
  const source = dom.outputFiles[0]!.text.replaceAll("<!--", "\\x3c!--").replaceAll("-->", "--\\x3e");
  const worker = await build({
    ...options, entryPoints: ["resource-worker-entry.ts"], globalName: "workerEntry",
    banner: { js: '"use strict";' },
    define: { RESOURCE_DOM_SOURCE: JSON.stringify(source + "\nresourceDOM.createDOM") },
  });
  return worker.outputFiles[0]!.text;
}
