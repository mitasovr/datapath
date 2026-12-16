import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";

const web = new URL("../../runtime/frontend/apps/web/", import.meta.url);
const {build} = createRequire(new URL("package.json",web))("esbuild");
for (const resource of ["table_browser","uploader","personal_budget","starter"]) {
  await build({
    absWorkingDir:fileURLToPath(new URL(resource === "starter" ? "../../runtime/cli/starter/" : `.datapath/resources/${resource}/ui/`,import.meta.url)),
    nodePaths:[fileURLToPath(new URL("node_modules/",web))],
    entryPoints:["app.tsx"], outfile:"bundle.js", jsx:"automatic",
    define:{"process.env.NODE_ENV":'"production"'}, bundle:true, minify:true,
  });
}
