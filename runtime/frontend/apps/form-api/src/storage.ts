import { mkdirSync } from "node:fs";
import { dirname, resolve, sep } from "node:path";
import Database from "better-sqlite3";
import { Kysely, SqliteDialect, sql, type ColumnDefinitionBuilder, type CreateTableBuilder } from "kysely";
import type { ColumnDefinition, TableDefinition } from "./schema-compiler.js";

type DynamicDatabase = Record<string, Record<string, unknown>>;


const SQLITE_TYPES = {
  string: "text",
  uuid: "text",
  integer: "integer",
  number: "real",
  boolean: "integer",
  json: "text",
} as const;

function configureColumn(builder: ColumnDefinitionBuilder, column: ColumnDefinition) {
  let configured = builder;
  if (column.required && !column.nullable) configured = configured.notNull();
  return configured;
}

function encodeValues(values: Record<string, unknown>) {
  return Object.fromEntries(Object.entries(values).map(([key, value]) => [
    key,
    typeof value === "object" && value !== null ? JSON.stringify(value) : value,
  ]));
}

export class SQLiteStorage {
  private readonly db: Kysely<DynamicDatabase>;

  constructor(path: string) {
    mkdirSync(dirname(path), { recursive: true });
    this.db = new Kysely<DynamicDatabase>({
      dialect: new SqliteDialect({ database: new Database(path) }),
    });
  }

  async ensureTable(definition: TableDefinition) {
    let table: CreateTableBuilder<string, "uuid" | "created_at"> = this.db.schema
      .createTable(definition.name)
      .ifNotExists()
      .addColumn("uuid", "text", (column) => column
        .primaryKey()
        .notNull()
        .defaultTo(sql`(
          lower(hex(randomblob(4))) || '-' ||
          lower(hex(randomblob(2))) || '-' ||
          '4' || substr(lower(hex(randomblob(2))), 2) || '-' ||
          substr('89ab', abs(random()) % 4 + 1, 1) ||
          substr(lower(hex(randomblob(2))), 2) || '-' ||
          lower(hex(randomblob(6)))
        )`))
      .addColumn("created_at", "text", (column) => column
        .notNull()
        .defaultTo(sql`(strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))`));

    for (const column of definition.columns) {
      table = table.addColumn(
        column.name,
        SQLITE_TYPES[column.type],
        (builder) => configureColumn(builder, column),
      );
    }
    await table.execute();
  }

  async insert(table: string, values: Record<string, unknown>) {
    return this.db.insertInto(table).values(encodeValues(values)).returningAll().executeTakeFirstOrThrow();
  }

  async insertMany(entries: Array<{ table: string; values: Record<string, unknown> }>) {
    return this.db.transaction().execute(async (transaction) => {
      const inserted: Record<string, unknown>[] = [];
      for (const entry of entries) {
        inserted.push(await transaction
          .insertInto(entry.table)
          .values(encodeValues(entry.values))
          .returningAll()
          .executeTakeFirstOrThrow());
      }
      return inserted;
    });
  }

  async replaceView(name: string, query: string) {
    await this.db.transaction().execute(async (transaction) => {
      await transaction.schema.dropView(name).ifExists().execute();
      await transaction.schema.createView(name).as(sql.raw(query)).execute();
    });
  }

  async destroy() {
    await this.db.destroy();
  }
}

export class StorageManager {
  private readonly stores = new Map<string, SQLiteStorage>();

  constructor(private readonly root: string) {}

  sqlite(resourceId: string, path: string) {
    const resourceRoot = resolve(this.root, resourceId);
    const databasePath = resolve(resourceRoot, path);
    if (databasePath !== resourceRoot && !databasePath.startsWith(`${resourceRoot}${sep}`)) {
      throw new Error(`SQLite path escapes resource storage: ${path}`);
    }
    const key = `${resourceId}:${path}`;
    let storage = this.stores.get(key);
    if (!storage) {
      storage = new SQLiteStorage(databasePath);
      this.stores.set(key, storage);
    }
    return storage;
  }

  async destroy() {
    await Promise.all([...this.stores.values()].map((storage) => storage.destroy()));
  }
}
