import { readFile } from "node:fs/promises";
import path from "node:path";
import {
  resourceManifestSchema,
  visualizationSchema,
  type CompiledResource,
} from "../../contracts/src/index.ts";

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
  const interfaceSpec = await readJsonObject(
    resolveInsideResource(resourceDirectory, interfaceEntry.file),
  );

  const queries = Object.fromEntries(
    await Promise.all(
      manifest.queries.map(async (entry) => {
        const queryFile = resolveInsideResource(resourceDirectory, entry.file);
        return [
          entry.id,
          { id: entry.id, document: await readFile(queryFile, "utf8") },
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
    queries,
    visualizations,
  };
}
