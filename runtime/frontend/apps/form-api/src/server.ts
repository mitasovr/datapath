import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { readFileSync } from "node:fs";
import { Ajv2020, type AnySchema, type ValidateFunction } from "ajv/dist/2020.js";
import { compileJsonSchema, type TableDefinition } from "./schema-compiler.js";
import { StorageManager, type SQLiteStorage } from "./storage.js";
import {
  parseUploads,
  readMultipart,
  replaceUploads,
  storeUploads,
} from "./uploads.js";

const DEFAULT_PORT = 3000;
const MAX_BODY_BYTES = 1024 * 1024;
const DEFAULT_DATA_TYPE_REGISTRY = "/runtime/data-types.json";
const DEFAULT_STORAGE_ROOT = "/data";

export interface DataTypeDefinition {
  type: string;
  table: string;
  resourceId: string;
  storage: {
    driver: "sqlite";
    path: string;
    views?: Array<{ name: string; query: string }>;
  };
  schema: AnySchema;
}

export type DataTypeRegistry = Record<string, DataTypeDefinition>;

interface PreparedDataType {
  resourceId: string;
  table: TableDefinition;
  validate: ValidateFunction;
  storage: SQLiteStorage;
}

function sendJson(response: ServerResponse, status: number, value: unknown) {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  response.end(JSON.stringify(value));
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    size += buffer.length;
    if (size > MAX_BODY_BYTES) throw new Error("Request body exceeds 1 MiB");
    chunks.push(buffer);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function prepareDataTypes(registry: DataTypeRegistry, storageRoot: string) {
  const ajv = new Ajv2020({ allErrors: true, allowUnionTypes: true });
  ajv.addFormat("uuid", /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i);
  const storageManager = new StorageManager(storageRoot);
  const prepared = new Map<string, PreparedDataType>();
  const initialization: Promise<void>[] = [];
  const views = new Map<string, { storage: SQLiteStorage; name: string; query: string }>();
  for (const [type, declaration] of Object.entries(registry)) {
    if (type !== declaration.type) throw new Error(`Data type registry key mismatch: ${type}`);
    if (declaration.storage.driver !== "sqlite") {
      throw new Error(`Unsupported storage driver: ${declaration.storage.driver}`);
    }
    const table = compileJsonSchema(declaration.table, declaration.schema);
    const storage = storageManager.sqlite(declaration.resourceId, declaration.storage.path);
    initialization.push(storage.ensureTable(table));
    for (const view of declaration.storage.views ?? []) {
      views.set(`${declaration.resourceId}:${declaration.storage.path}:${view.name}`, {
        storage,
        ...view,
      });
    }
    prepared.set(type, {
      resourceId: declaration.resourceId,
      table,
      storage,
      validate: ajv.compile(declaration.schema),
    });
  }
  const ready = Promise.all(initialization)
    .then(() => Promise.all([...views.values()].map((view) => (
      view.storage.replaceView(view.name, view.query)
    ))))
    .then(() => undefined);
  void ready.catch(() => undefined);
  return {
    prepared,
    ready,
    storageManager,
  };
}

export function createRequestHandler(registry: DataTypeRegistry, storageRoot: string) {
  const runtime = prepareDataTypes(registry, storageRoot);
  const handler = async function handleRequest(request: IncomingMessage, response: ServerResponse) {
    if (request.method === "GET" && request.url === "/healthz") {
      await runtime.ready;
      sendJson(response, 200, { status: "ok" });
      return;
    }
    if (request.url !== "/api/forms") {
      sendJson(response, 404, { error: "Not found" });
      return;
    }
    if (request.method !== "POST") {
      response.setHeader("Allow", "POST");
      sendJson(response, 405, { error: "Method not allowed" });
      return;
    }
    const contentType = request.headers["content-type"] ?? "";
    const isJson = contentType.startsWith("application/json");
    const isMultipart = contentType.startsWith("multipart/form-data");
    if (!isJson && !isMultipart) {
      sendJson(response, 415, { error: "Content-Type must be application/json or multipart/form-data" });
      return;
    }
    await runtime.ready;
    let payload: unknown;
    let parsedUploads: Awaited<ReturnType<typeof parseUploads>> = [];
    try {
      if (isMultipart) {
        const multipart = await readMultipart(request);
        payload = multipart.fields;
        parsedUploads = await parseUploads(multipart.files);
      } else {
        payload = await readJson(request);
      }
    } catch (error) {
      sendJson(response, 400, {
        error: error instanceof Error ? error.message : "Invalid form body",
      });
      return;
    }
    if (typeof payload !== "object" || payload === null) {
      sendJson(response, 422, { error: "Form payload must be a JSON object or non-empty array" });
      return;
    }
    const batchPayload = Array.isArray(payload) ? payload : undefined;
    const isBatch = batchPayload !== undefined;
    if (batchPayload && (isMultipart || batchPayload.length === 0)) {
      sendJson(response, 422, {
        error: isMultipart ? "Multipart batches are not supported" : "Form payload array must not be empty",
      });
      return;
    }
    const records = batchPayload ?? [payload];
    const preparedRecords: Array<{
      record: Record<string, unknown>;
      dataType: PreparedDataType;
      values: Record<string, unknown>;
    }> = [];
    for (const [index, candidate] of records.entries()) {
      if (typeof candidate !== "object" || candidate === null || Array.isArray(candidate)) {
        sendJson(response, 422, { error: "Form entity must be a JSON object", index });
        return;
      }
      const record = candidate as Record<string, unknown>;
      const type = record.type;
      if (typeof type !== "string" || !type) {
        sendJson(response, 422, { error: "Form entity requires a string type", index });
        return;
      }
      const dataType = runtime.prepared.get(type);
      if (!dataType) {
        sendJson(response, 422, { error: `Unknown form type: ${type}`, index });
        return;
      }
      const uploadsToStore = isMultipart ? replaceUploads(record, parsedUploads) : [];
      if (!dataType.validate(record)) {
        sendJson(response, 422, {
          error: "Form validation failed",
          index,
          details: dataType.validate.errors,
        });
        return;
      }
      await storeUploads(uploadsToStore, storageRoot, dataType.resourceId);
      preparedRecords.push({
        record,
        dataType,
        values: Object.fromEntries(Object.entries(record).filter(([name]) => name !== "type")),
      });
    }
    const storage = preparedRecords[0]!.dataType.storage;
    if (preparedRecords.some((entry) => entry.dataType.storage !== storage)) {
      sendJson(response, 422, { error: "Form batch must use one storage transaction" });
      return;
    }
    if (isBatch) {
      const inserted = await storage.insertMany(preparedRecords.map((entry) => ({
        table: entry.dataType.table.name,
        values: entry.values,
      })));
      sendJson(response, 200, preparedRecords.map((entry, index) => ({
        ...entry.record,
        uuid: inserted[index]!.uuid,
        created_at: inserted[index]!.created_at,
      })));
    } else {
      const entry = preparedRecords[0]!;
      await storage.insert(entry.dataType.table.name, entry.values);
      sendJson(response, 200, entry.record);
    }
  };
  return { handler, close: () => runtime.storageManager.destroy() };
}

function loadDataTypeRegistry(path = process.env.DATA_TYPE_REGISTRY_PATH ?? DEFAULT_DATA_TYPE_REGISTRY) {
  return JSON.parse(readFileSync(path, "utf8")) as DataTypeRegistry;
}

export function startServer(
  port = Number(process.env.PORT ?? DEFAULT_PORT),
  host = "0.0.0.0",
  registry = loadDataTypeRegistry(),
  storageRoot = process.env.STORAGE_ROOT ?? DEFAULT_STORAGE_ROOT,
) {
  const application = createRequestHandler(registry, storageRoot);
  const server = createServer((request, response) => {
    application.handler(request, response).catch((error: unknown) => {
      sendJson(response, 500, {
        error: error instanceof Error ? error.message : "Internal server error",
      });
    });
  }).listen(port, host, () => console.log(`Datapath form API listening on port ${port}`));
  server.on("close", () => void application.close());
  return server;
}

if (process.env.NODE_ENV !== "test") startServer();
