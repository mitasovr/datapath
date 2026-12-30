import { z } from "zod";
import manifest from "../../../../contracts/schemas/resource.schema.json";

const fileEntrySchema = z.object({
  id: z.string().min(1),
  file: z.string().min(1),
});

const queryEntrySchema = fileEntrySchema.extend({
  smokeVariables: z.record(z.string(), z.unknown()).optional(),
}).strict();

const storageIdentifierSchema = z.string().regex(/^[a-z][a-z0-9_]*$/);
const dataTypeEntrySchema = z.object({
  type: storageIdentifierSchema,
  schema: z.string().min(1),
  table: storageIdentifierSchema,
  writeCheck: storageIdentifierSchema.optional(),
}).strict();

const exactVersion = z.string().regex(new RegExp(manifest.$defs.exactVersion.pattern));
const slotNames = z.array(z.string().regex(/\S/)).refine(
  names => new Set(names).size === names.length, "Duplicate slot name within a role",
);

export const resourceManifestSchema = z.object({
  manifestVersion: z.literal(1),
  id: storageIdentifierSchema,
  version: exactVersion,
  dependencies: z.record(storageIdentifierSchema, exactVersion).optional(),
  ui: z.object({
    script: z.string().min(1),
    styles: z.string().min(1).optional(),
    slots: z.object({hosts: slotNames.optional(), provides: slotNames.optional()}).strict().optional(),
  }).strict().optional(),
  queries: z.array(queryEntrySchema).optional(),
  schemas: z.array(fileEntrySchema).optional(),
  restConnectors: z.record(storageIdentifierSchema, z.object({
    file: z.string().regex(/^rest[/][a-z][a-z0-9_]*[.](json|ya?ml)$/),
  }).strict()).optional(),
  restConnections: z.record(storageIdentifierSchema, z.object({
    restConnector: storageIdentifierSchema,
    prefill: z.object({domain: z.string().optional()}).strict().optional(),
  }).strict()).optional(),
  storage: z.discriminatedUnion("driver", [z.object({
    driver: z.literal("sqlite"),
    path: z.string().regex(/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9._-]+(?:\/[A-Za-z0-9._-]+)*$/),
  }).strict(), z.object({
    driver: z.literal("duckdb"),
    path: z.string().regex(/^[a-zA-Z0-9_-]+[.]duckdb$/),
    restMounts: z.array(z.object({
      restConnection: storageIdentifierSchema, schema: storageIdentifierSchema,
    }).strict()).min(1).optional(),
  }).strict()]).optional(),
  dataTypes: z.array(dataTypeEntrySchema).optional(),
  eventSource: z.string().regex(/^[a-z][a-z0-9_]*$/).optional(),
  connectors: z.record(storageIdentifierSchema, z.union([
    z.object({
      file: z.string().regex(/^connectors[/][a-z][a-z0-9_]*[.]ya?ml$/),
    }).strict(),
    z.object({
      type: z.string().regex(/^source-[a-z][a-z0-9-]*$/),
    }).strict(),
  ])).optional(),
  connections: z.record(z.string().regex(/^[a-z][a-z0-9_]*$/), z.object({
    config: z.record(z.string(), z.unknown()).optional(),
    configuredCatalog: z.string().regex(/^catalogs[/][a-z][a-z0-9_]*[.](json|ya?ml)$/),
    connector: z.string().regex(/^[a-z][a-z0-9_]*$/),
    destination: z.string().regex(/^(?!sqlite_)[a-z][a-z0-9_]*$/),
  }).strict()).optional(),
  hasura: z.string().min(1).optional(),
}).strict().refine(m => {
  if (m.storage?.driver !== "duckdb") return !m.restConnections && !m.restConnectors;
  if (m.connectors || m.connections || m.eventSource ||
      (m.dataTypes && (!m.dataTypes.length || m.dataTypes.some(d => d.writeCheck)))) return false;
  const mounts = m.storage.restMounts;
  if (!mounts) return !m.restConnections && !m.restConnectors;
  const connections = m.restConnections, connectors = m.restConnectors;
  return !!connections && !!connectors && Object.keys(connections).length === mounts.length &&
    new Set(mounts.map(x => x.schema)).size === mounts.length &&
    new Set(mounts.map(x => x.restConnection)).size === mounts.length &&
    mounts.every(x => {
      const connection = connections[x.restConnection];
      return connection && Object.hasOwn(connectors, connection.restConnector);
    });
}, "Invalid DuckDB or REST resource declarations");

export type ResourceManifest = z.infer<typeof resourceManifestSchema>;
export interface CompiledInterface { source: string; styles?: string }

export interface CompiledQuery {
  id: string;
  document: string;
  smokeVariables?: Record<string, unknown>;
}

export interface CompiledResource {
  workerQueryFields?: readonly string[];
  workerFormTypes?: readonly string[];
  id: string;
  ui?: CompiledInterface;
  queries: Record<string, CompiledQuery>;
}
