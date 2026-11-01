import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import {
  compileProject,
  compileResource,
  type CompiledProject,
} from "../../packages/project-loader/src/index.ts";

const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
const defaultProjectDirectory = path.resolve(
  currentDirectory,
  "../../../../examples/ui-vega/.datapath",
);
const explicitResourceDirectory = process.env.DATAPATH_RESOURCE
  ? path.resolve(process.env.DATAPATH_RESOURCE)
  : undefined;

async function compileDevelopmentProject(): Promise<CompiledProject> {
  if (!explicitResourceDirectory) return compileProject(defaultProjectDirectory);
  const resource = await compileResource(explicitResourceDirectory);
  return { defaultResource: resource.id, resources: { [resource.id]: resource } };
}

function datapathResourcePlugin(): Plugin {
  return {
    name: "datapath-resource",
    configureServer(server) {
      let compiled = compileDevelopmentProject();
      server.middlewares.use(async (request, response, next) => {
        if (request.url === "/runtime/index.json") {
          const project = await compiled;
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify({
            defaultResource: project.defaultResource,
            resources: Object.keys(project.resources).map((id) => ({
              id,
              file: `resources/${id}.json`,
            })),
          }));
          return;
        }
        if (request.url?.startsWith("/runtime/resources/")) {
          const id = path.basename(request.url, ".json");
          const resource = (await compiled).resources[id];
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
      const watchedDirectory = explicitResourceDirectory ?? defaultProjectDirectory;
      server.watcher.add(path.join(watchedDirectory, "**/*"));
      const reloadResource = (file: string) => {
        if (!file.startsWith(watchedDirectory)) return;
        compiled = compileDevelopmentProject();
        server.ws.send({ type: "full-reload" });
      };
      server.watcher.on("add", reloadResource);
      server.watcher.on("change", reloadResource);
      server.watcher.on("unlink", reloadResource);
    },
  };
}

export default defineConfig({
  plugins: [react(), datapathResourcePlugin()],
  server: {
    proxy: {
      "/graphql": "http://127.0.0.1:3281",
    },
  },
});
