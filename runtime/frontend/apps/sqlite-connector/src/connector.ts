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
    relationships: {},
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

type QueryField = Record<string, unknown>;
type Row = Record<string, unknown>;

function queryFields(query: QueryField) {
  const fields = query.fields;
  if (!fields || typeof fields !== "object" || Array.isArray(fields)) throw new Error("NDC query requires fields");
  return Object.entries(fields) as [string, QueryField][];
}

function selectColumns(collection: Collection, fields: [string, QueryField][], available: Set<string>) {
  return fields.map(([alias, field]) => {
    if (field?.type !== "column" || typeof field.column !== "string" || !available.has(field.column)) {
      throw new Error(`Unsupported field: ${alias}`);
    }
    return { alias, column: field.column, element: arrayElement(collection.jsonArrayColumns, field.column) };
  });
}

function projectRow(collection: Collection, selections: ReturnType<typeof selectColumns>, row: Row) {
  return Object.fromEntries(selections.map(({ alias, column, element }) => [
    alias, element ? decodeArray(row[column], `${collection.name}.${column}`, element) : row[column],
  ]));
}

async function readRows(collection: Collection, query: QueryField, available: Set<string>, selected: string[],
  matching: { column: string; values: unknown[] }[] = []) {
  if (query.aggregates) throw new Error("Aggregates are not supported");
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

  let statement = collection.database.selectFrom(collection.name).select([...new Set(selected)]);
  if (query.predicate != null) {
    for (const filter of equalityFilters(query.predicate, available)) {
      statement = statement.where(filter.column, "=", filter.value);
    }
  }
  for (const { column, values } of matching) {
    statement = statement.where(column, "in", sql`(select value from json_each(${JSON.stringify(values)}))`);
  }
  for (const order of ordering) statement = statement.orderBy(order.column, order.direction);
  const limit = naturalNumber(query.limit, "limit");
  const offset = naturalNumber(query.offset, "offset");
  if (limit !== undefined) statement = statement.limit(limit);
  if (offset !== undefined) statement = statement.offset(offset);
  return statement.execute();
}

async function planRelationship(collections: Collection[], request: QueryField, field: QueryField, available: Set<string>) {
  const definitions = request.collection_relationships as Record<string, QueryField> | undefined;
  const definition = typeof field.relationship === "string" && definitions && Object.hasOwn(definitions, field.relationship)
    ? definitions[field.relationship] : undefined;
  const target = collections.find(collection => collection.name === definition?.target_collection);
  const nested = field.query as QueryField | undefined;
  if (!target || !nested || Object.keys(field.arguments ?? {}).length || Object.keys(definition?.arguments ?? {}).length) {
    throw new Error("Unsupported relationship");
  }
  const targetColumns = new Set((await columns(target)).map(column => column.name));
  const mapping = Object.entries(definition?.column_mapping ?? {}).map(([source, path]) => {
    const destination = Array.isArray(path) && path.length === 1 ? path[0] : undefined;
    if (!available.has(source) || typeof destination !== "string" || !targetColumns.has(destination)) {
      throw new Error("Only direct column relationship mappings are supported");
    }
    return [source, destination] as const;
  });
  if (!mapping.length) throw new Error("Relationship requires a column mapping");
  const selections = selectColumns(target, queryFields(nested), targetColumns);
  return { target, nested, targetColumns, mapping, selections };
}

export async function query(collections: Collection[], body: unknown) {
  if (typeof body !== "object" || body === null || Array.isArray(body)) throw new Error("NDC query must be an object");
  const request = body as QueryField;
  const collection = collections.find(item => item.name === request.collection);
  if (!collection) throw new Error(`Unknown collection: ${String(request.collection)}`);
  if (Object.keys(request.arguments ?? {}).length) throw new Error("Collection arguments are not supported");
  if (request.variables) throw new Error("Query variables are not supported");
  const query = request.query as QueryField | undefined;
  if (!query || typeof query !== "object") throw new Error("NDC query.query must be an object");

  const available = new Set((await columns(collection)).map(column => column.name));
  const fields = queryFields(query);
  const selections = selectColumns(collection, fields.filter(([, field]) => field?.type !== "relationship"), available);
  const relationships = await Promise.all(fields.filter(([, field]) => field?.type === "relationship")
    .map(async ([alias, field]) => ({ alias, ...await planRelationship(collections, request, field, available) })));
  const rows = await readRows(collection, query, available, [
    ...selections.map(item => item.column),
    ...relationships.flatMap(item => item.mapping.map(([source]) => source)),
  ]);
  const result = rows.map(row => projectRow(collection, selections, row));
  for (const { alias, target, nested, targetColumns, mapping, selections } of relationships) {
    const offset = naturalNumber(nested.offset, "offset") ?? 0;
    const limit = naturalNumber(nested.limit, "limit");
    const groups = new Map<string, Row[]>();
    if (rows.length) {
      // Read the target once for all parents, then match the complete composite key.
      const linked = await readRows(target, { ...nested, limit: undefined, offset: undefined }, targetColumns,
        [...selections.map(item => item.column), ...mapping.map(([, column]) => column)],
        mapping.map(([source, column]) => ({
          column, values: [...new Set(rows.map(row => row[source]).filter(value => value != null))],
        })));
      for (const row of linked) {
        const key = JSON.stringify(mapping.map(([, column]) => row[column]));
        const projected = projectRow(target, selections, row);
        const group = groups.get(key);
        if (group) group.push(projected);
        else groups.set(key, [projected]);
      }
    }
    result.forEach((projected, index) => {
      const row = rows[index]!;
      const key = JSON.stringify(mapping.map(([source]) => row[source]));
      projected[alias] = { rows: (groups.get(key) ?? []).slice(offset, limit === undefined ? undefined : offset + limit) };
    });
  }
  return [{ rows: result }];
}

export function openDatabase(path: string) {
  return new Kysely<DynamicDatabase>({
    dialect: new SqliteDialect({ database: new Database(path, { readonly: true, fileMustExist: true }) }),
  });
}
