import { readFile } from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import {
  resourceManifestSchema,
  routeTreeSchema,
  validateRouteTree,
  visualizationSchema,
  type CompiledResource,
  type RouteNode,
  type RouteTree,
} from "../../contracts/src/index.ts";

const projectManifestSchema = z.object({
  version: z.literal(1),
  id: z.string().min(1),
  resources: z.array(z.object({ path: z.string().min(1) }).strict()).min(1),
}).strict();

export interface CompiledProject {
  defaultResource: string;
  resources: Record<string, CompiledResource>;
}

async function readJson(file: string): Promise<unknown> {
  try {
    return JSON.parse(await readFile(file, "utf8"));
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(`Cannot read JSON file ${file}: ${message}`);
  }
}

async function readJsonObject(file: string): Promise<Record<string, unknown>> {
  const value = await readJson(file);
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error(`Expected a JSON object in ${file}`);
  }
  return value as Record<string, unknown>;
}

function resolveInsideResource(resourceDirectory: string, relativeFile: string): string {
  const root = path.resolve(resourceDirectory);
  const resolved = path.resolve(root, relativeFile);
  if (resolved !== root && !resolved.startsWith(`${root}${path.sep}`)) {
    throw new Error(`Resource file escapes its directory: ${relativeFile}`);
  }
  return resolved;
}

function findById<T extends { id: string; file: string }>(
  entries: T[],
  id: string,
  kind: string,
): T {
  const entry = entries.find((candidate) => candidate.id === id);
  if (!entry) {
    throw new Error(`Unknown ${kind} "${id}"`);
  }
  return entry;
}

export async function compileResource(resourceDirectory: string): Promise<CompiledResource> {
  const manifestFile = path.join(resourceDirectory, "index.json");
  const manifest = resourceManifestSchema.parse(await readJson(manifestFile));

  const interfaceEntry = findById(
    manifest.interfaces,
    manifest.entrypoint.interface,
    "interface",
  );
  const interfaces = Object.fromEntries(await Promise.all(
    manifest.interfaces.map(async (entry) => [
      entry.id,
      await readJsonObject(resolveInsideResource(resourceDirectory, entry.file)),
    ] as const),
  ));
  const interfaceSpec = interfaces[interfaceEntry.id]!;

  let routes: RouteTree | undefined;
  if (manifest.routing) {
    const routingFile = resolveInsideResource(resourceDirectory, manifest.routing.file);
    routes = routeTreeSchema.parse(await readJson(routingFile));
    const issues = validateRouteTree(routes, new Set(Object.keys(interfaces)));
    if (issues.length > 0) {
      throw new Error(`Invalid route tree: ${issues.join("; ")}`);
    }
  }

  const dependencies: Record<string, string> = {};
  for (const dependency of manifest.dependencies ?? []) {
    if (dependencies[dependency.alias] !== undefined) {
      throw new Error(`Duplicate dependency alias "${dependency.alias}"`);
    }
    dependencies[dependency.alias] = dependency.resource;
  }

  const routeIds = new Set<string>();
  if (routes) {
    function collectRouteIds(node: RouteNode) {
      routeIds.add(node.id);
      for (const child of node.children ?? []) collectRouteIds(child);
    }
    collectRouteIds(routes.root);
  }
  const routeExports: Record<string, string> = {};
  for (const routeExport of manifest.routeExports ?? []) {
    if (routeExports[routeExport.id] !== undefined) {
      throw new Error(`Duplicate route export "${routeExport.id}"`);
    }
    if (!routeIds.has(routeExport.route)) {
      throw new Error(`Route export "${routeExport.id}" references unknown route "${routeExport.route}"`);
    }
    routeExports[routeExport.id] = routeExport.route;
  }

  const queries = Object.fromEntries(
    await Promise.all(
      manifest.queries.map(async (entry) => {
        const queryFile = resolveInsideResource(resourceDirectory, entry.file);
        return [
          entry.id,
          {
            id: entry.id,
            document: await readFile(queryFile, "utf8"),
            smokeVariables: entry.smokeVariables,
          },
        ] as const;
      }),
    ),
  );

  const visualizations = Object.fromEntries(
    await Promise.all(
      manifest.visualizations.map(async (entry) => {
        const declarationFile = resolveInsideResource(resourceDirectory, entry.file);
        const declaration = visualizationSchema.parse(await readJson(declarationFile));
        if (declaration.id !== entry.id) {
          throw new Error(
            `Visualization id mismatch: manifest uses "${entry.id}", file declares "${declaration.id}"`,
          );
        }
        if (!queries[declaration.data.queryId]) {
          throw new Error(
            `Visualization "${entry.id}" uses unknown query "${declaration.data.queryId}"`,
          );
        }
        const specFile = resolveInsideResource(
          path.dirname(declarationFile),
          declaration.spec.$file,
        );
        const spec = await readJsonObject(specFile);
        return [entry.id, { ...declaration, spec }] as const;
      }),
    ),
  );

  return {
    id: manifest.id,
    interface: interfaceSpec,
    interfaces,
    routes,
    dependencies: Object.keys(dependencies).length > 0 ? dependencies : undefined,
    routeExports: Object.keys(routeExports).length > 0 ? routeExports : undefined,
    queries,
    visualizations,
  };
}

export async function compileProject(projectDirectory: string): Promise<CompiledProject> {
  const root = path.resolve(projectDirectory);
  const manifest = projectManifestSchema.parse(await readJson(path.join(root, "project.json")));
  const compiled = await Promise.all(manifest.resources.map(async (entry) => {
    const resourceDirectory = path.resolve(root, entry.path);
    if (resourceDirectory !== root && !resourceDirectory.startsWith(`${root}${path.sep}`)) {
      throw new Error(`Resource path escapes its project: ${entry.path}`);
    }
    return compileResource(resourceDirectory);
  }));
  const resources: Record<string, CompiledResource> = {};
  for (const resource of compiled) {
    if (resources[resource.id]) throw new Error(`Duplicate resource id "${resource.id}"`);
    resources[resource.id] = resource;
  }
  return { defaultResource: compiled[0]!.id, resources };
}
