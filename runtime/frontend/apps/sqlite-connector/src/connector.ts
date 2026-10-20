import Database from "better-sqlite3";
import { Kysely, SqliteDialect, sql } from "kysely";

type DynamicDatabase = Record<string, Record<string, unknown>>;

export interface Collection {
  name: string;
  database: Kysely<DynamicDatabase>;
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
const nullable = (type: ReturnType<typeof named>) => ({ type: "nullable", underlying_type: type });

async function columns(collection: Collection) {
  const result = await sql<{ name: string; type: string; notnull: number }>`pragma table_info(${sql.raw(collection.name)})`
    .execute(collection.database);
  return result.rows.map((column) => ({
    name: column.name,
    scalar: /INT/i.test(column.type) ? "int" : "text",
    nullable: column.notnull === 0,
  }));
}

export async function schema(collections: Collection[]) {
  const objectTypes: Record<string, unknown> = {};
  for (const collection of collections) {
    objectTypes[collection.name] = {
      fields: Object.fromEntries((await columns(collection)).map((column) => [
        column.name,
        { type: column.nullable ? nullable(named(column.scalar)) : named(column.scalar) },
      ])),
      foreign_keys: {},
    };
  }
  return {
    scalar_types: {
      text: { representation: { type: "string" }, aggregate_functions: {}, comparison_operators: {}, extraction_functions: {} },
      int: { representation: { type: "int32" }, aggregate_functions: {}, comparison_operators: {}, extraction_functions: {} },
    },
    object_types: objectTypes,
    collections: collections.map(({ name }) => ({ name, arguments: {}, type: name, uniqueness_constraints: {} })),
    functions: [],
    procedures: [],
  };
}

function naturalNumber(value: unknown, name: string) {
  if (value === undefined || value === null) return undefined;
  if (!Number.isSafeInteger(value) || (value as number) < 0) throw new Error(`${name} must be a non-negative integer`);
  return value as number;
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
  if (query.aggregates || query.predicate) throw new Error("Aggregates and predicates are not supported");

  const available = new Set((await columns(collection)).map((column) => column.name));
  const fields = query.fields as Record<string, Record<string, unknown>> | undefined;
  if (!fields || typeof fields !== "object" || Array.isArray(fields)) throw new Error("NDC query requires fields");
  const selections = Object.entries(fields).map(([alias, field]) => {
    if (field?.type !== "column" || typeof field.column !== "string" || !available.has(field.column)) {
      throw new Error(`Unsupported field: ${alias}`);
    }
    return { alias, column: field.column };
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
  for (const order of ordering) statement = statement.orderBy(order.column, order.direction);
  const limit = naturalNumber(query.limit, "limit");
  const offset = naturalNumber(query.offset, "offset");
  if (limit !== undefined) statement = statement.limit(limit);
  if (offset !== undefined) statement = statement.offset(offset);
  const rows = await statement.execute();
  return [{ rows: rows.map((row) => Object.fromEntries(selections.map(({ alias, column }) => [alias, row[column]]))) }];
}

export function openDatabase(path: string) {
  return new Kysely<DynamicDatabase>({
    dialect: new SqliteDialect({ database: new Database(path, { readonly: true, fileMustExist: true }) }),
  });
}
