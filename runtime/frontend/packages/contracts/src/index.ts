import { z } from "zod";

const identifierSchema = z.string().regex(/^[A-Za-z][A-Za-z0-9_]*$/);

const fileEntrySchema = z.object({
  id: z.string().min(1),
  file: z.string().min(1),
});

export const resourceManifestSchema = z.object({
  version: z.literal(1),
  id: z.string().min(1),
  entrypoint: z.object({
    interface: z.string().min(1),
  }),
  interfaces: z.array(fileEntrySchema).min(1),
  queries: z.array(fileEntrySchema),
  schemas: z.array(fileEntrySchema).optional(),
  storage: z.object({
    driver: z.literal("sqlite"),
    path: z.string().regex(/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9._-]+(?:\/[A-Za-z0-9._-]+)*$/),
    views: z.array(fileEntrySchema).optional(),
  }).optional(),
  dataTypes: z.array(z.string().min(1)).optional(),
  visualizations: z.array(fileEntrySchema),
});

export const graphqlDataSourceSchema = z.object({
  source: z.literal("graphql"),
  queryId: z.string().min(1),
  endpoint: z.string().min(1),
  variables: z.record(z.string(), z.unknown()).optional(),
  resultPath: z.array(z.string().min(1)).min(1),
});

export const visualizationSchema = z.object({
  version: z.literal(1),
  id: z.string().min(1),
  renderer: z.enum(["vega-lite", "task-tracker"]),
  title: z.string().optional(),
  spec: z.object({
    $file: z.string().min(1),
  }),
  data: graphqlDataSourceSchema,
});

export type ResourceManifest = z.infer<typeof resourceManifestSchema>;
export type VisualizationDeclaration = z.infer<typeof visualizationSchema>;
export type GraphqlDataSource = z.infer<typeof graphqlDataSourceSchema>;

export interface CompiledVisualization extends Omit<VisualizationDeclaration, "spec"> {
  spec: Record<string, unknown>;
}

export interface CompiledQuery {
  id: string;
  document: string;
}

export interface CompiledResource {
  id: string;
  interface: Record<string, unknown>;
  queries: Record<string, CompiledQuery>;
  visualizations: Record<string, CompiledVisualization>;
}
