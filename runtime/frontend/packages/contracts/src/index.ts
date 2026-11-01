import { z } from "zod";

const identifierSchema = z.string().regex(/^[A-Za-z][A-Za-z0-9_]*$/);

const fileEntrySchema = z.object({
  id: z.string().min(1),
  file: z.string().min(1),
});

const queryEntrySchema = fileEntrySchema.extend({
  smokeVariables: z.record(z.string(), z.unknown()).optional(),
}).strict();

const routePathSchema = z.string().regex(
  /^(?!(?:.*\/)?\.{1,2}(?:\/|$))(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*)(?:\/(?:[A-Za-z0-9._-]+|:[A-Za-z][A-Za-z0-9_]*))*$/,
);

export interface RouteNode {
  id: string;
  path?: string;
  index?: true;
  interface?: string;
  mount?: { dependency: string };
  children?: RouteNode[];
}

export const routeNodeSchema: z.ZodType<RouteNode> = z.lazy(() => z.object({
  id: identifierSchema,
  path: routePathSchema.optional(),
  index: z.literal(true).optional(),
  interface: identifierSchema.optional(),
  mount: z.object({ dependency: identifierSchema }).strict().optional(),
  children: z.array(routeNodeSchema).optional(),
}).strict().superRefine((node, context) => {
  if (node.index && node.path !== undefined) {
    context.addIssue({
      code: "custom",
      message: "An index route cannot declare a path",
      path: ["path"],
    });
  }
  if (node.index && node.children !== undefined) {
    context.addIssue({
      code: "custom",
      message: "An index route cannot declare children",
      path: ["children"],
    });
  }
  if (node.mount) {
    for (const field of ["index", "interface", "children"] as const) {
      if (node[field] !== undefined) {
        context.addIssue({
          code: "custom",
          message: `A mount route cannot declare ${field}`,
          path: [field],
        });
      }
    }
  }
}));

export const routeTreeSchema = z.object({
  version: z.literal(1),
  root: routeNodeSchema,
}).strict();

export type RouteTree = z.infer<typeof routeTreeSchema>;

function normalizedRoutePath(path: string): string {
  return path
    .split("/")
    .map((segment) => segment.startsWith(":") ? ":" : segment)
    .join("/");
}

export function validateRouteTree(
  tree: RouteTree,
  interfaceIds: ReadonlySet<string>,
): string[] {
  const issues: string[] = [];
  const routeIds = new Set<string>();

  function visit(node: RouteNode) {
    if (routeIds.has(node.id)) {
      issues.push(`duplicate route id "${node.id}"`);
    }
    routeIds.add(node.id);

    if (node.interface !== undefined && !interfaceIds.has(node.interface)) {
      issues.push(`route "${node.id}" references unknown interface "${node.interface}"`);
    }

    const dynamicParameters = (node.path ?? "")
      .split("/")
      .filter((segment) => segment.startsWith(":"));
    if (new Set(dynamicParameters).size !== dynamicParameters.length) {
      issues.push(`route "${node.id}" repeats a dynamic parameter in path "${node.path}"`);
    }

    const children = node.children ?? [];
    if (children.filter((child) => child.index).length > 1) {
      issues.push(`route "${node.id}" has multiple index routes`);
    }

    const siblingPaths = new Map<string, string>();
    for (const child of children) {
      if (child.path !== undefined) {
        const normalized = normalizedRoutePath(child.path);
        const existing = siblingPaths.get(normalized);
        if (existing !== undefined) {
          issues.push(
            `routes "${existing}" and "${child.id}" have a colliding sibling path`,
          );
        } else {
          siblingPaths.set(normalized, child.id);
        }
      }
      visit(child);
    }
  }

  visit(tree.root);
  return issues;
}

export const resourceManifestSchema = z.object({
  version: z.literal(1),
  id: z.string().min(1),
  entrypoint: z.object({
    interface: z.string().min(1),
  }),
  interfaces: z.array(fileEntrySchema).min(1),
  queries: z.array(queryEntrySchema),
  routing: z.object({
    file: z.string().min(1),
  }).strict().optional(),
  routeExports: z.array(z.object({
    id: identifierSchema,
    route: identifierSchema,
  }).strict()).optional(),
  dependencies: z.array(z.object({
    alias: identifierSchema,
    resource: identifierSchema,
  }).strict()).optional(),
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
  smokeVariables?: Record<string, unknown>;
}

export interface CompiledResource {
  id: string;
  interface: Record<string, unknown>;
  interfaces?: Record<string, Record<string, unknown>>;
  routes?: RouteTree;
  routeExports?: Record<string, string>;
  dependencies?: Record<string, string>;
  queries: Record<string, CompiledQuery>;
  visualizations: Record<string, CompiledVisualization>;
}
