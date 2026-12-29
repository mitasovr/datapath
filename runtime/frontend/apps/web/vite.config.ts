import { bundleWorker } from "./bundle-worker";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const resourceWorkerPath = "assets/resource-worker-entry.js";
const resourceWorkerPolicy = "default-src 'none'; script-src 'unsafe-eval'; connect-src 'none'; worker-src 'none'";

function resourceWorkerPlugin(base: string): Plugin {
  return {
    name: "datapath-resource-worker-entry",
    async configureServer(server) {
      const source = await bundleWorker();
      server.middlewares.use((request, response, next) => {
        if (request.url !== base + resourceWorkerPath) return next();
        response.setHeader("Content-Type", "text/javascript");
        response.setHeader("Content-Security-Policy", resourceWorkerPolicy);
        response.end(source);
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use((request, response, next) => {
        if (request.url === base + resourceWorkerPath) {
          response.setHeader("Content-Security-Policy", resourceWorkerPolicy);
        }
        next();
      });
    },
    async generateBundle() {
      this.emitFile({ type: "asset", fileName: resourceWorkerPath, source: await bundleWorker() });
    },
  };
}

export default defineConfig(({command}) => {
  if (command === "build") {
    return {base: "./", plugins: [react(), resourceWorkerPlugin("/")]};
  }
  // Serve the same compiled snapshot that supplies the data endpoints.
  const endpoint = process.env.DATAPATH_GRAPHQL;
  if (!endpoint) throw new Error("Set DATAPATH_GRAPHQL to the selected runtime endpoint");
  const url = new URL(endpoint);
  if (!/^https?:$/.test(url.protocol) || url.username || url.password || url.search || url.hash ||
      !/^\/(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]*$/.test(url.pathname)) {
    throw new Error("Invalid runtime endpoint");
  }
  const base = url.pathname.replace(/\/?$/, "/");
  const proxy = Object.fromEntries(["graphql","api/","runtime/","health"].map(path => [base + path, url.origin]));
  return {
    base,
    plugins: [react(), resourceWorkerPlugin(base), {
      name: "datapath-base",
      transformIndexHtml() {
        return [{tag:"base", attrs:{href:base}, injectTo:"head-prepend" as const}];
      },
    }],
    server: {proxy},
  };
});
