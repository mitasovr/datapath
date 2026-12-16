import { readFile } from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import type { CompiledResource } from "../../contracts/src/index.ts";

export interface ResourceCatalogEntry {
  id: string;
  label: string;
  prefix: string;
  isDefault: boolean;
}

export interface CompiledProject {
  defaultResource: string;
  resourceCatalog: ResourceCatalogEntry[];
  resources: Record<string, CompiledResource>;
}

const compiledIndexSchema = z.object({
  defaultResource: z.string().min(1),
  graphqlResources: z.record(z.string(), z.object({ id: z.string(), scope: z.string() })).optional(),
  resources: z.array(z.object({
    id: z.string().min(1),
    label: z.string().min(1),
    file: z.string().min(1),
    prefix: z.string().min(1),
    isDefault: z.boolean(),
  }).strict()).min(1),
}).strict();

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

export async function loadCompiledProject(frontendDirectory: string): Promise<CompiledProject> {
  const root = path.resolve(frontendDirectory);
  const index = compiledIndexSchema.parse(await readJson(path.join(root, "index.json")));
  const resources: Record<string, CompiledResource> = {};
  const resourceCatalog: ResourceCatalogEntry[] = [];
  for (const entry of index.resources) {
    const file = path.resolve(root, entry.file);
    if (file !== root && !file.startsWith(`${root}${path.sep}`)) {
      throw new Error(`Compiled resource file escapes its directory: ${entry.file}`);
    }
    const resource = await readJsonObject(file) as unknown as CompiledResource;
    if (resource.id !== entry.id) {
      throw new Error(`Compiled resource id mismatch: index uses "${entry.id}"`);
    }
    if (resources[entry.id]) throw new Error(`Duplicate compiled resource id "${entry.id}"`);
    resources[entry.id] = resource;
    resourceCatalog.push({
      id: entry.id,
      label: entry.label,
      prefix: entry.prefix,
      isDefault: entry.isDefault,
    });
  }
  const defaults = resourceCatalog.filter((entry) => entry.isDefault);
  if (defaults.length !== 1 || defaults[0]?.id !== index.defaultResource) {
    throw new Error("Compiled project must identify exactly one matching default resource");
  }
  return { defaultResource: index.defaultResource, resourceCatalog, resources };
}
