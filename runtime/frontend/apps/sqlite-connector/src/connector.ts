import Database from "better-sqlite3";
import { Kysely, SqliteDialect, sql } from "kysely";

type DynamicDatabase = Record<string, Record<string, unknown>>;

type JsonArrayElement = "json" | "text";
export type JsonArrayColumns = string[] | Record<string, JsonArrayElement>;

export interface Collection {
  name: string;
  database: Kysely<DynamicDatabase>;
  jsonArrayColumns?: JsonArrayColumns;
}

export const capabilities = {
  version: "0.2.4",
  capabilities: {
    query: {},
    mutation: {},
    relationships: null,
  },
};

const named = (name: string) => ({ type: "named", name });
const jsonArray = (element: JsonArrayElement) => ({ type: "array", element_type: named(element) });
const nullable = (type: ReturnType<typeof named> | ReturnType<typeof jsonArray>) => ({ type: "nullable", underlying_type: type });

function arrayElement(columns: JsonArrayColumns | undefined, column: string): JsonArrayElement | undefined {
  if (Array.isArray(columns)) return columns.includes(column) ? "json" : undefined;
  return columns && Object.hasOwn(columns, column) ? columns[column] : undefined;
}

async function columns(collection: Collection) {
  const result = await sql<{ name: string; type: string; notnull: number }>`pragma table_info(${sql.raw(collection.name)})`
    .execute(collection.database);
  return result.rows.map((column) => {
    const element = arrayElement(collection.jsonArrayColumns, column.name);
    return {
      name: column.name,
      type: element ? jsonArray(element) : named(/INT/i.test(column.type) ? "int" : "text"),
      nullable: column.notnull === 0,
    };
  });
}

export async function schema(collections: Collection[]) {
  const objectTypes: Record<string, unknown> = {};
  const collectionSchemas = [];
  for (const collection of collections) {
    const collectionColumns = await columns(collection);
    objectTypes[collection.name] = {
      fields: Object.fromEntries(collectionColumns.map((column) => [
        column.name,
        { type: column.nullable ? nullable(column.type) : column.type },
      ])),
      foreign_keys: {},
    };
    collectionSchemas.push({
      name: collection.name,
      arguments: {},
      type: collection.name,
      uniqueness_constraints: collectionColumns.some((column) => column.name === "uuid")
        ? { uuid: { unique_columns: ["uuid"] } }
        : {},
    });
  }
  return {
    scalar_types: {
      json: { representation: { type: "json" }, aggregate_functions: {}, comparison_operators: {}, extraction_functions: {} },
      text: { representation: { type: "string" }, aggregate_functions: {}, comparison_operators: { _eq: { type: "equal" } }, extraction_functions: {} },
      int: { representation: { type: "int32" }, aggregate_functions: {}, comparison_operators: { _eq: { type: "equal" } }, extraction_functions: {} },
    },
    object_types: objectTypes,
    collections: collectionSchemas,
    functions: [],
    procedures: [],
  };
}

function naturalNumber(value: unknown, name: string) {
  if (value === undefined || value === null) return undefined;
  if (!Number.isSafeInteger(value) || (value as number) < 0) throw new Error(`${name} must be a non-negative integer`);
  return value as number;
}

function decodeArray(value: unknown, field: string, element: JsonArrayElement): unknown[] | null {
  if (value === null) return null;
  let parsed: unknown;
  if (typeof value === "string") {
    try {
      parsed = JSON.parse(value);
    } catch {
      throw new Error(`Invalid JSON in ${field}`);
    }
  }
  if (!Array.isArray(parsed)) throw new Error(`Expected JSON array in ${field}`);
  if (element === "text" && parsed.some((item) => typeof item !== "string")) {
    throw new Error(`Expected string elements in ${field}`);
  }
  return parsed;
}

type Equality = { column: string; value: string | number };

function equalityFilters(predicate: unknown, available: Set<string>): Equality[] {
  if (typeof predicate !== "object" || predicate === null || Array.isArray(predicate)) {
    throw new Error("Invalid query predicate");
  }
  const expression = predicate as Record<string, unknown>;
  if (expression.type === "and") {
    if (!Array.isArray(expression.expressions)) throw new Error("Invalid conjunction");
    return expression.expressions.flatMap(child => equalityFilters(child, available));
  }
  const column = expression.column as Record<string, unknown> | undefined;
  const value = expression.value as Record<string, unknown> | undefined;
  if (
    expression.type !== "binary_comparison_operator"
    || expression.operator !== "_eq"
    || column?.type !== "column"
    || typeof column.name !== "string"
    || !available.has(column.name)
    || (Array.isArray(column.path) && column.path.length > 0)
    || value?.type !== "scalar"
    || (typeof value.value !== "string" && typeof value.value !== "number")
  ) {
    throw new Error("Only direct scalar equality predicates are supported");
  }
  return [{ column: column.name, value: value.value }];
}

export async function query(collections: Collection[], body: unknown) {
  if (typeof body !== "object" || body === null || Array.isArray(body)) throw new Error("NDC query must be an object");
  const request = body as Record<string, unknown>;
  const collection = collections.find((item) => item.name === request.collection);
  if (!collection) throw new Error(`Unknown collection: ${String(request.collection)}`);
  if (request.arguments && Object.keys(request.arguments as object).length) throw new Error("Collection arguments are not supported");
  if (request.variables) throw new Error("Query variables are not supported");
  const query = request.query as Record<string, unknown> | undefined;
  if (!query || typeof query !== "object" || Array.isArray(query)) throw new Error("NDC query.query must be an object");
  if (query.aggregates) throw new Error("Aggregates are not supported");

  const available = new Set((await columns(collection)).map((column) => column.name));
  const fields = query.fields as Record<string, Record<string, unknown>> | undefined;
  if (!fields || typeof fields !== "object" || Array.isArray(fields)) throw new Error("NDC query requires fields");
  const selections = Object.entries(fields).map(([alias, field]) => {
    if (field?.type !== "column" || typeof field.column !== "string" || !available.has(field.column)) {
      throw new Error(`Unsupported field: ${alias}`);
    }
    return { alias, column: field.column, element: arrayElement(collection.jsonArrayColumns, field.column) };
  });
  const orderBy = query.order_by as { elements?: Array<Record<string, unknown>> } | undefined;
  const ordering = (orderBy?.elements ?? []).map((element) => {
    const target = element.target as Record<string, unknown> | undefined;
    const path = target?.path as unknown[] | undefined;
    if (target?.type !== "column" || typeof target.name !== "string" || !available.has(target.name) || (path?.length ?? 0) > 0) {
      throw new Error("Only direct column ordering is supported");
    }
    if (element.order_direction !== "asc" && element.order_direction !== "desc") throw new Error("Invalid order direction");
    return { column: target.name, direction: element.order_direction as "asc" | "desc" };
  });

  let statement = collection.database.selectFrom(collection.name).select([...new Set(selections.map(({ column }) => column))]);
  if (query.predicate != null) {
    for (const filter of equalityFilters(query.predicate, available)) {
      statement = statement.where(filter.column, "=", filter.value);
    }
  }
  for (const order of ordering) statement = statement.orderBy(order.column, order.direction);
  const limit = naturalNumber(query.limit, "limit");
  const offset = naturalNumber(query.offset, "offset");
  if (limit !== undefined) statement = statement.limit(limit);
  if (offset !== undefined) statement = statement.offset(offset);
  const rows = await statement.execute();
  return [{ rows: rows.map((row) => Object.fromEntries(selections.map(({ alias, column, element }) => [
    alias, element ? decodeArray(row[column], `${collection.name}.${column}`, element) : row[column],
  ]))) }];
}

export function openDatabase(path: string) {
  return new Kysely<DynamicDatabase>({
    dialect: new SqliteDialect({ database: new Database(path, { readonly: true, fileMustExist: true }) }),
  });
}
