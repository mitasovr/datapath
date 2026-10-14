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
const virtualModuleId = "virtual:datapath-resource";
const resolvedVirtualModuleId = `\0${virtualModuleId}`;

function datapathResourcePlugin(): Plugin {
  return {
    name: "datapath-resource",
    resolveId(id) {
      return id === virtualModuleId ? resolvedVirtualModuleId : undefined;
    },
    async load(id) {
      if (id !== resolvedVirtualModuleId) return undefined;
      const resource = await compileResource(resourceDirectory);
      return `export default ${JSON.stringify(resource)};`;
    },
    configureServer(server) {
      server.watcher.add(path.join(resourceDirectory, "**/*"));
      server.watcher.on("change", (file) => {
        if (!file.startsWith(resourceDirectory)) return;
        const module = server.moduleGraph.getModuleById(resolvedVirtualModuleId);
        if (module) server.moduleGraph.invalidateModule(module);
        server.ws.send({ type: "full-reload" });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), datapathResourcePlugin()],
});
