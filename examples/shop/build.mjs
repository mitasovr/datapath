import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";

const web = new URL("../../runtime/frontend/apps/web/", import.meta.url);
const {build} = createRequire(new URL("package.json", web))("esbuild");
const schema = new URL("../../runtime/contracts/schemas/resource.schema.json", import.meta.url);
const {storageIdentifier, exactVersion} = JSON.parse(readFileSync(schema, "utf8")).$defs;
const {dependencies} = JSON.parse(readFileSync(new URL("app/index.json", import.meta.url), "utf8"));
const packages = ["app"];
for (const [id, version] of Object.entries(dependencies)) {
  if (!new RegExp(storageIdentifier.pattern).test(id) || typeof version !== "string" ||
      !new RegExp(exactVersion.pattern).test(version)) {
    throw new Error("Expected a resource ID and a pinned release version");
  }
  packages.push(`${id}/${version}`);
}
for (const directory of packages) {
  await build({
    absWorkingDir: fileURLToPath(new URL(`${directory}/ui/`, import.meta.url)),
    nodePaths: [fileURLToPath(new URL("node_modules/", web))],
    entryPoints: ["app.jsx"],
    outfile: "bundle.js",
    jsx: "automatic",
    loader: {".graphql": "text"},
    define: {"process.env.NODE_ENV": '"production"'},
    bundle: true,
    minify: true,
  });
}
