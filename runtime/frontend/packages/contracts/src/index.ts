import { z } from "zod";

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
  visualizations: z.array(fileEntrySchema),
});

export const visualizationSchema = z.object({
  version: z.literal(1),
  id: z.string().min(1),
  renderer: z.literal("vega-lite"),
  title: z.string().optional(),
  spec: z.object({
    $file: z.string().min(1),
  }),
});

export type ResourceManifest = z.infer<typeof resourceManifestSchema>;
export type VisualizationDeclaration = z.infer<typeof visualizationSchema>;

export interface CompiledVisualization extends Omit<VisualizationDeclaration, "spec"> {
  spec: Record<string, unknown>;
}

export interface CompiledResource {
  id: string;
  interface: Record<string, unknown>;
  visualizations: Record<string, CompiledVisualization>;
}
