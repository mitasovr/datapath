import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { readFileSync } from "node:fs";
import { resolve, sep } from "node:path";
import { capabilities, openDatabase, query, schema, type Collection, type JsonArrayColumns } from "./connector.js";

const MAX_BODY_BYTES = 1024 * 1024;
const DEFAULT_REGISTRY = "/runtime/sqlite-collections.json";
const DEFAULT_STORAGE_ROOT = "/data";

interface RegistryEntry {
  resourceId: string;
  collections: Array<{ name: string; jsonArrayColumns?: JsonArrayColumns }>;
  storage: { driver: "sqlite"; path: string };
}

type Registry = Record<string, RegistryEntry>;

function sendJson(response: ServerResponse, status: number, value: unknown) {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  response.end(JSON.stringify(value));
}

async function readJson(request: IncomingMessage) {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    size += buffer.length;
    if (size > MAX_BODY_BYTES) throw new Error("Request body exceeds 1 MiB");
    chunks.push(buffer);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8")) as unknown;
}

export function prepareResources(registry: Registry, storageRoot: string) {
  const databases = new Map<string, ReturnType<typeof openDatabase>>();
  const resources = new Map<string, Map<string, Collection>>();
  for (const entry of Object.values(registry)) {
    if (entry.storage.driver !== "sqlite") continue;
    const resourceRoot = resolve(storageRoot, entry.resourceId);
    const path = resolve(resourceRoot, entry.storage.path);
    if (path !== resourceRoot && !path.startsWith(`${resourceRoot}${sep}`)) throw new Error(`SQLite path escapes resource storage: ${entry.storage.path}`);
    let database = databases.get(path);
    if (!database) {
      database = openDatabase(path);
      databases.set(path, database);
    }
    const collections = resources.get(entry.resourceId) ?? new Map<string, Collection>();
    for (const view of entry.collections) collections.set(view.name, { name: view.name, database, jsonArrayColumns: view.jsonArrayColumns });
    resources.set(entry.resourceId, collections);
  }
  return { resources, close: () => Promise.all([...databases.values()].map((database) => database.destroy())) };
}

export function startServer(
  port = Number(process.env.PORT ?? 3000),
  host = "0.0.0.0",
  registry = JSON.parse(readFileSync(process.env.SQLITE_COLLECTION_REGISTRY_PATH ?? DEFAULT_REGISTRY, "utf8")) as Registry,
  storageRoot = process.env.STORAGE_ROOT ?? DEFAULT_STORAGE_ROOT,
) {
  const runtime = prepareResources(registry, storageRoot);
  const server = createServer(async (request, response) => {
    try {
      if (request.method === "GET" && request.url === "/healthz") {
        sendJson(response, 200, { status: "ok" });
        return;
      }
      const match = request.url?.match(/^\/ndc\/([A-Za-z0-9_-]+)\/(capabilities|schema|query)$/);
      if (!match) {
        sendJson(response, 404, { message: "Not found" });
        return;
      }
      const collections = [...(runtime.resources.get(match[1]!)?.values() ?? [])];
      if (!collections.length) {
        sendJson(response, 404, { message: `Unknown NDC resource: ${match[1]}` });
        return;
      }
      if (match[2] === "capabilities" && request.method === "GET") sendJson(response, 200, capabilities);
      else if (match[2] === "schema" && request.method === "GET") sendJson(response, 200, await schema(collections));
      else if (match[2] === "query" && request.method === "POST") sendJson(response, 200, await query(collections, await readJson(request)));
      else {
        response.setHeader("Allow", match[2] === "query" ? "POST" : "GET");
        sendJson(response, 405, { message: "Method not allowed" });
      }
    } catch (error) {
      sendJson(response, 400, { message: error instanceof Error ? error.message : "Invalid request" });
    }
  }).listen(port, host, () => console.log(`Datapath SQLite connector listening on port ${port}`));
  server.on("close", () => void runtime.close());
  return server;
}

if (process.env.NODE_ENV !== "test") startServer();
