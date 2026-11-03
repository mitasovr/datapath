import { z } from "zod";

const identifierSchema = z.string().regex(/^[A-Za-z][A-Za-z0-9_]*$/);

const stringSearchParameterSchema = z.object({
  type: z.literal("string"),
  allowEmpty: z.boolean().optional(),
  default: z.string().optional(),
}).strict().superRefine((value, context) => {
  if (value.allowEmpty === false && value.default === "") {
    context.addIssue({ code: "custom", message: "default cannot be empty" });
  }
});

const enumSearchParameterSchema = z.object({
  type: z.literal("enum"),
  values: z.array(z.string()).min(1).refine((values) => new Set(values).size === values.length),
  default: z.string().optional(),
}).strict().superRefine((value, context) => {
  if (value.default !== undefined && !value.values.includes(value.default)) {
    context.addIssue({ code: "custom", message: "default must be one of values" });
  }
});

const numericSearchParameterFields = {
  minimum: z.number().finite().optional(),
  maximum: z.number().finite().optional(),
};

function validateNumericBounds(
  value: { minimum?: number; maximum?: number; default?: number },
  context: z.RefinementCtx,
) {
  if (value.minimum !== undefined && value.maximum !== undefined
    && value.minimum > value.maximum) {
    context.addIssue({ code: "custom", message: "minimum cannot exceed maximum" });
  }
  if (value.default !== undefined && (
    (value.minimum !== undefined && value.default < value.minimum)
    || (value.maximum !== undefined && value.default > value.maximum)
  )) {
    context.addIssue({ code: "custom", message: "default is outside the allowed range" });
  }
}

const integerSearchParameterSchema = z.object({
  type: z.literal("integer"),
  ...numericSearchParameterFields,
  default: z.number().int().optional(),
}).strict().superRefine(validateNumericBounds);

const numberSearchParameterSchema = z.object({
  type: z.literal("number"),
  ...numericSearchParameterFields,
  default: z.number().finite().optional(),
}).strict().superRefine(validateNumericBounds);

const booleanSearchParameterSchema = z.object({
  type: z.literal("boolean"),
  default: z.boolean().optional(),
}).strict();

export const searchScalarParameterSchema = z.union([
  stringSearchParameterSchema,
  enumSearchParameterSchema,
  integerSearchParameterSchema,
  numberSearchParameterSchema,
  booleanSearchParameterSchema,
]);

export type SearchScalarParameterDeclaration = z.infer<typeof searchScalarParameterSchema>;

function searchScalarAccepts(
  declaration: SearchScalarParameterDeclaration,
  value: unknown,
): boolean {
  if (declaration.type === "string") {
    return typeof value === "string" && (value !== "" || declaration.allowEmpty !== false);
  }
  if (declaration.type === "enum") {
    return typeof value === "string" && declaration.values.includes(value);
  }
  if (declaration.type === "boolean") return typeof value === "boolean";
  if (typeof value !== "number" || !Number.isFinite(value)) return false;
  if (declaration.type === "integer" && !Number.isInteger(value)) return false;
  return (declaration.minimum === undefined || value >= declaration.minimum)
    && (declaration.maximum === undefined || value <= declaration.maximum);
}

export const searchParameterSchema = z.union([
  searchScalarParameterSchema,
  z.object({
    type: z.literal("array"),
    items: searchScalarParameterSchema,
    default: z.array(z.union([z.string(), z.number(), z.boolean()])).optional(),
  }).strict().superRefine((value, context) => {
    if (Object.hasOwn(value.items, "default")) {
      context.addIssue({ code: "custom", path: ["items", "default"], message: "array items cannot declare a default" });
    }
    if (value.default?.some((item) => !searchScalarAccepts(value.items, item))) {
      context.addIssue({ code: "custom", path: ["default"], message: "array default contains an invalid item" });
    }
  }),
]);

export type SearchParameterDeclaration = z.infer<typeof searchParameterSchema>;
export type SearchParameterDeclarations = Record<string, SearchParameterDeclaration>;

export const searchParameterDeclarationsSchema = z.record(
  identifierSchema,
  searchParameterSchema,
);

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
  search?: SearchParameterDeclarations;
  children?: RouteNode[];
}

export const routeNodeSchema: z.ZodType<RouteNode> = z.lazy(() => z.object({
  id: identifierSchema,
  path: routePathSchema.optional(),
  index: z.literal(true).optional(),
  interface: identifierSchema.optional(),
  search: searchParameterDeclarationsSchema.optional(),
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

  function visit(node: RouteNode, inheritedSearch = new Set<string>()) {
    if (routeIds.has(node.id)) {
      issues.push(`duplicate route id "${node.id}"`);
    }
    routeIds.add(node.id);

    const effectiveSearch = new Set(inheritedSearch);
    for (const name of Object.keys(node.search ?? {})) {
      if (effectiveSearch.has(name)) {
        issues.push(
          `route "${node.id}" redeclares search parameter "${name}" from an ancestor`,
        );
      }
      effectiveSearch.add(name);
    }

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
      visit(child, effectiveSearch);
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
  schemas: z.array(fileEntrySchema).optional(),
  storage: z.object({
    driver: z.literal("sqlite"),
    path: z.string().regex(/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9._-]+(?:\/[A-Za-z0-9._-]+)*$/),
    views: z.array(fileEntrySchema).optional(),
  }).optional(),
  dataTypes: z.array(z.string().min(1)).optional(),
  visualizations: z.array(fileEntrySchema),
  steampipe: z.string().min(1).optional(),
  sql: z.array(z.string().min(1)).optional(),
  hasura: z.string().min(1).optional(),
}).strict();

const graphqlDataSourceShape = {
  source: z.literal("graphql"),
  queryId: z.string().min(1),
  endpoint: z.string().min(1),
  variables: z.record(z.string(), z.unknown()).optional(),
  parameterBindings: z.record(z.string().min(1), z.string().min(1)).optional(),
  resultPath: z.array(z.string().min(1)).min(1),
};

function rejectDuplicateVariableSources(
  value: { variables?: Record<string, unknown>; parameterBindings?: Record<string, string> },
  context: z.RefinementCtx,
) {
  for (const name of Object.keys(value.parameterBindings ?? {})) {
    if (Object.hasOwn(value.variables ?? {}, name)) {
      context.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["parameterBindings", name],
        message: `GraphQL variable ${JSON.stringify(name)} cannot be declared in both variables and parameterBindings`,
      });
    }
  }
}

export const graphqlDataSourceSchema = z.object(graphqlDataSourceShape)
  .superRefine(rejectDuplicateVariableSources);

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
  queries: Record<string, CompiledQuery>;
  visualizations: Record<string, CompiledVisualization>;
}
