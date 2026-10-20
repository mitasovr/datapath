import type { AnySchema } from "ajv";

export type LogicalType = "string" | "integer" | "number" | "boolean" | "uuid" | "json";

export interface ColumnDefinition {
  name: string;
  type: LogicalType;
  required: boolean;
  nullable: boolean;
}

export interface TableDefinition {
  name: string;
  columns: ColumnDefinition[];
}

const IDENTIFIER = /^[A-Za-z][A-Za-z0-9_]*$/;
const SYSTEM_COLUMNS = new Set(["uuid", "created_at"]);

function requireIdentifier(value: string, label: string) {
  if (!IDENTIFIER.test(value)) throw new Error(`${label} is not a valid identifier: ${value}`);
}

function schemaObject(value: unknown, label: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error(`${label} must be a JSON Schema object`);
  }
  return value as Record<string, unknown>;
}

function compileType(name: string, schema: Record<string, unknown>): Pick<ColumnDefinition, "type" | "nullable"> {
  const declared = Array.isArray(schema.type) ? schema.type : [schema.type];
  const nullable = declared.includes("null");
  const types = declared.filter((item) => item !== "null");
  if (schema.format === "uuid" && types.length === 1 && types[0] === "string") {
    return { type: "uuid", nullable };
  }
  if (types.length !== 1 || typeof types[0] !== "string") {
    if (Array.isArray(schema.enum) && schema.enum.every((item) => typeof item === "string")) {
      return { type: "string", nullable };
    }
    throw new Error(`Property ${name} must declare one supported JSON Schema type`);
  }
  switch (types[0]) {
    case "string":
    case "integer":
    case "number":
    case "boolean":
      return { type: types[0], nullable };
    case "object":
    case "array":
      return { type: "json", nullable };
    default:
      throw new Error(`Property ${name} uses unsupported type: ${types[0]}`);
  }
}

export function compileJsonSchema(table: string, input: AnySchema): TableDefinition {
  requireIdentifier(table, "Table name");
  const schema = schemaObject(input, "Data type schema");
  if (schema.type !== "object") throw new Error("Data type schema must have type object");
  const properties = schemaObject(schema.properties, "Data type schema properties");
  const required = new Set(Array.isArray(schema.required) ? schema.required : []);
  const columns: ColumnDefinition[] = [];
  for (const [name, propertyValue] of Object.entries(properties)) {
    requireIdentifier(name, "Property name");
    if (name === "type") continue;
    if (SYSTEM_COLUMNS.has(name)) throw new Error(`Property ${name} is reserved by the runtime`);
    const property = schemaObject(propertyValue, `Property ${name}`);
    columns.push({ name, required: required.has(name), ...compileType(name, property) });
  }
  return { name: table, columns };
}
