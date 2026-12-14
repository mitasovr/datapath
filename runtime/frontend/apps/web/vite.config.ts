import { build as bundle } from "esbuild";
import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import {
  loadCompiledProject,
  type CompiledProject,
} from "../../packages/project-loader/src/index.ts";

const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
const defaultProjectDirectory = path.resolve(
  currentDirectory,
  "../../../../examples/ui-vega/.datapath",
);
const projectDirectory = path.resolve(process.env.DATAPATH_PROJECT ?? defaultProjectDirectory);
const compiler = path.resolve(currentDirectory, "../../../data/scripts/compile_resources.py");
const execFileAsync = promisify(execFile);

async function compileDevelopmentProject(): Promise<{ project: CompiledProject; output: string }> {
  const output = await mkdtemp(path.join(os.tmpdir(), "datapath-dev-compiled-"));
  try {
    await execFileAsync(process.env.DATAPATH_PYTHON ?? process.env.PYTHON ?? "python3", [
      compiler,
      "--project", projectDirectory,
      "--output", output,
    ]);
    return { project: await loadCompiledProject(path.join(output, "frontend")), output };
  } catch (error) {
    await rm(output, { recursive: true, force: true });
    throw error;
  }
}

async function watchedDirectories(): Promise<string[]> {
  const manifest = JSON.parse(await readFile(path.join(projectDirectory, "project.json"), "utf8")) as {
    resources?: Array<{ path?: string }>;
  };
  return [
    projectDirectory,
    ...(manifest.resources ?? []).flatMap((entry) => typeof entry.path === "string"
      ? [path.resolve(projectDirectory, entry.path)]
      : []),
  ];
}

const resourceWorkerPath = "assets/resource-worker-entry.js";
const resourceWorkerPolicy = "default-src 'none'; script-src 'unsafe-eval'; connect-src 'none'; worker-src 'none'";

function resourceWorkerPlugin(): Plugin {
  const bundleWorker = async () => {
    const result = await bundle({
      entryPoints: [path.resolve(currentDirectory, "../../packages/ui-runtime/src/resource-worker-entry.ts")],
      bundle: true,
      format: "iife",
      banner: { js: '"use strict";' },
      write: false,
      minify: true,
    });
    const [output] = result.outputFiles;
    if (!output) throw new Error("Resource worker bundle is empty");
    return output.text;
  };
  return {
    name: "datapath-resource-worker-entry",
    async configureServer(server) {
      const source = await bundleWorker();
      server.middlewares.use((request, response, next) => {
        if (request.url !== `/${resourceWorkerPath}`) return next();
        response.setHeader("Content-Type", "text/javascript");
        response.setHeader("Content-Security-Policy", resourceWorkerPolicy);
        response.end(source);
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use((request, response, next) => {
        if (request.url === `/${resourceWorkerPath}`) {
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

function datapathResourcePlugin(): Plugin {
  return {
    name: "datapath-resource",
    async configureServer(server) {
      let active = await compileDevelopmentProject();
      const retiredOutputs: string[] = [];
      server.middlewares.use(async (request, response, next) => {
        const requestUrl = new URL(request.url ?? "/", "http://datapath.local");
        if (requestUrl.pathname === "/") {
          const defaultEntry = active.project.resourceCatalog.find((entry) => entry.isDefault);
          if (!defaultEntry) {
            response.statusCode = 500;
            response.end("Default resource not found");
            return;
          }
          response.statusCode = 307;
          response.setHeader(
            "Location",
            `/${defaultEntry.prefix}${requestUrl.search}`,
          );
          response.end();
          return;
        }
        if (request.url === "/runtime/index.json") {
          const project = active.project;
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify({
            defaultResource: project.defaultResource,
            resources: project.resourceCatalog.map((entry) => ({
              ...entry,
              file: `resources/${entry.id}.json`,
            })),
          }));
          return;
        }
        if (request.url?.startsWith("/runtime/resources/")) {
          const id = path.basename(request.url, ".json");
          const resource = active.project.resources[id];
          if (!resource) {
            response.statusCode = 404;
            response.end("Resource not found");
            return;
          }
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify(resource));
          return;
        }
        next();
      });
      const watched = await watchedDirectories();
      server.watcher.add(watched.map((directory) => path.join(directory, "**/*")));
      let recompiling = false;
      const reloadResource = async (file: string) => {
        if (recompiling || !watched.some((directory) => file.startsWith(directory))) return;
        recompiling = true;
        try {
          const candidate = await compileDevelopmentProject();
          retiredOutputs.push(active.output);
          active = candidate;
          server.ws.send({ type: "full-reload" });
        } catch (error) {
          server.config.logger.error(`Datapath compilation failed; keeping last-known-good output: ${String(error)}`);
        } finally {
          recompiling = false;
        }
      };
      server.watcher.on("add", reloadResource);
      server.watcher.on("change", reloadResource);
      server.watcher.on("unlink", reloadResource);
      server.httpServer?.once("close", () => {
        void Promise.all([active.output, ...retiredOutputs].map((output) => rm(output, {
          recursive: true,
          force: true,
        })));
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), resourceWorkerPlugin(), datapathResourcePlugin()],
  server: {
    proxy: {
      "/graphql": process.env.DATAPATH_GRAPHQL ?? "http://127.0.0.1:3281",
    },
  },
});
