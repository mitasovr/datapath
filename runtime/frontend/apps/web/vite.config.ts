import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { compileResource } from "../../packages/project-loader/src/index.ts";

const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
const defaultResourceDirectory = path.resolve(
  currentDirectory,
  "../../../../examples/ui-vega/.datapath/resources/dashboard",
);
const resourceDirectory = path.resolve(
  process.env.DATAPATH_RESOURCE ?? defaultResourceDirectory,
);

function datapathResourcePlugin(): Plugin {
  return {
    name: "datapath-resource",
    configureServer(server) {
      let compiled = compileResource(resourceDirectory);
      server.middlewares.use(async (request, response, next) => {
        if (request.url === "/runtime/index.json") {
          const resource = await compiled;
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify({
            defaultResource: resource.id,
            resources: [{ id: resource.id, file: `resources/${resource.id}.json` }],
          }));
          return;
        }
        if (request.url?.startsWith("/runtime/resources/")) {
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify(await compiled));
          return;
        }
        next();
      });
      server.watcher.add(path.join(resourceDirectory, "**/*"));
      const reloadResource = (file: string) => {
        if (!file.startsWith(resourceDirectory)) return;
        compiled = compileResource(resourceDirectory);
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
