import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";

const web = new URL("../../runtime/frontend/apps/web/", import.meta.url);
const {build} = createRequire(new URL("package.json", web))("esbuild");
for (const name of ["shop", "basket", "offers"]) {
  await build({
    absWorkingDir: fileURLToPath(new URL(`.datapath/resources/${name}/ui/`, import.meta.url)),
    nodePaths: [fileURLToPath(new URL("node_modules/", web))],
    entryPoints: ["app.jsx"],
    outfile: "bundle.js",
    jsx: "automatic",
    define: {"process.env.NODE_ENV": '"production"'},
    bundle: true,
    minify: true,
  });
}
