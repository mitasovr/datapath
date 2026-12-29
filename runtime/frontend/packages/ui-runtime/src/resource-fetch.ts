import {runtimePath} from "./runtime-path";
import { Kind, parse, type SelectionSetNode } from "graphql";

type Message = { url: string; method: string; body: string; upload?: {key:string; field:string} };
type Reply = { status: number; body: string; contentType: string };
export type ResourceRequest = (message: Message) => Promise<Reply>;

export function workerFetch(send: ResourceRequest): typeof fetch {
  return async (input, init) => {
    const url = input instanceof Request ? input.url : String(input);
    const request = new Request(input instanceof Request ? input : new URL(url, "https://resource.invalid"), init);
    const { status, body, contentType } = await send({
      url, method: request.method, body: await request.text(),
    });
    return new Response([204, 205, 304].includes(status) ? null : body, {
      status, headers: { "Content-Type": contentType },
    });
  };
}

function allowed(query: string, prefixes: readonly string[], fields: readonly string[]) {
  const { definitions } = parse(query, { maxTokens: 4096, noLocation: true });
  const operations = definitions.filter(d => d.kind === Kind.OPERATION_DEFINITION);
  if (!operations.length || operations.some(op => op.operation !== "query")) return false;
  const fragments = new Map<string, SelectionSetNode>();
  for (const def of definitions) {
    if (def.kind === Kind.OPERATION_DEFINITION) continue;
    if (def.kind !== Kind.FRAGMENT_DEFINITION || fragments.has(def.name.value)) return false;
    fragments.set(def.name.value, def.selectionSet);
  }
  // Only follow spreads at query depth. Composition guarantees local relationships.
  const visiting = new Set<string>();
  const checked = new Set<string>();
  function check(set: SelectionSetNode): boolean {
    return set.selections.every(node => {
      if (node.kind === Kind.INLINE_FRAGMENT) return check(node.selectionSet);
      if (node.kind === Kind.FRAGMENT_SPREAD) {
        const name = node.name.value;
        if (checked.has(name)) return true;
        if (visiting.has(name)) return false;
        const fragment = fragments.get(name);
        visiting.add(name);
        if (!fragment || !check(fragment)) return false;
        visiting.delete(name);
        checked.add(name);
        return true;
      }
      const name = node.name.value;
      return name === "__schema" || name === "__type"
        || fields.includes(name) || prefixes.some(prefix => name.startsWith(prefix));
    });
  }
  return operations.every(op => check(op.selectionSet));
}

function error(status: number, message: string): Reply {
  return { status, body: JSON.stringify({ errors: [{ message }] }), contentType: "application/json" };
}

function validateForm(payload: unknown, types: readonly string[]): Reply | undefined {
  const records = Array.isArray(payload) ? payload : [payload];
  if (!records.length) return error(400, "Empty batch");
  for (const record of records) {
    if (!record || Array.isArray(record) || typeof record.type !== "string" || !record.type) {
      return error(400, "Explicit form type required");
    }
    if (!types.includes(record.type)) return error(403, "Form outside resource policy");
  }
}

export function resourceRequest(
  prefixes: readonly string[], signal: AbortSignal, formTypes: readonly string[] = [],
  queryFields: readonly string[] = [],
  resolveFile?: (key: string) => File | undefined,
): ResourceRequest {
  return async message => {
    const url = message?.url;
    if (signal.aborted || (url !== "/graphql" && url !== "/api/forms")) return error(403, "Forbidden");
    if (message.method !== "POST") return error(405, "POST required");
    if (typeof message.body !== "string") return error(400, "Expected JSON");
    if (message.body.length > 65536) return error(413, "Request too large");
    let body: string | FormData;
    if (message.upload && url !== "/api/forms") return error(403,"Upload outside forms");
    try {
      const payload = JSON.parse(message.body);
      if (url === "/api/forms") {
        const failure = validateForm(payload, formTypes);
        if (failure) return failure;
        if (message.upload) {
          const {field,key} = message.upload;
          if (Array.isArray(payload) || Object.keys(payload).length !== 1 ||
              typeof field !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(field) ||
              field === "type" || typeof key !== "string") return error(400,"Invalid upload");
          const file = resolveFile?.(key);
          if (!file) return error(403,"File selection expired");
          body = new FormData();
          body.append("type",payload.type);
          body.append(field,file);
        } else body = JSON.stringify(payload);
      } else {
        const { query, variables, operationName } = payload;
        if (typeof query !== "string" ||
            (variables != null && (typeof variables !== "object" || Array.isArray(variables))) ||
            (operationName != null && typeof operationName !== "string")) {
          return error(400, "Invalid GraphQL request");
        }
        if (!allowed(query, prefixes, queryFields)) return error(403, "Query outside resource policy");
        body = JSON.stringify({ query, variables, operationName });
      }
    } catch {
      return error(400, "Invalid request");
    }
    try {
      const response = await fetch(runtimePath(url), {
        method: "POST", ...(typeof body === "string" && {headers: { "Content-Type": "application/json" }}),
        mode: "same-origin", credentials: "same-origin", redirect: "error", body, signal,
      });
      if (url === "/api/forms" && response.ok && typeof window !== "undefined") {
        window.dispatchEvent(new Event("datapath:form-accepted"));
      }
      return {
        status: response.status, body: await response.text(),
        contentType: response.headers.get("content-type") ?? "application/json",
      };
    } catch {
      return error(502, "Service unavailable");
    }
  };
}
