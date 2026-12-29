import { MAX_MUTATION_SIZE } from "./resource-dom-updates";

/** Only plain JSON records can cross a placement boundary. */
export function encodeContext(value: unknown): string {
  const active = new Set<object>();
  function invalid(): never {
    throw new TypeError("Invalid slot context");
  }

  // Bound expansion as we walk. Repeated references are valid JSON data
  // but can expand exponentially even when the input graph is small.
  let json = "";
  function append(text: string) {
    if (json.length + text.length > MAX_MUTATION_SIZE) invalid();
    json += text;
  }

  // Read descriptors instead of invoking getters or toJSON. Stringify only
  // primitives so holes, unsupported fields and non-finite numbers cannot vanish.
  function write(item: unknown): void {
    if (typeof item === "string" && item.length > MAX_MUTATION_SIZE) invalid();
    if (item === null || typeof item === "boolean" || typeof item === "string" ||
        (typeof item === "number" && Number.isFinite(item) && !Object.is(item, -0))) {
      return append(JSON.stringify(item));
    }
    if (typeof item !== "object" || active.has(item)) return invalid();
    const array = Array.isArray(item);
    const proto = Object.getPrototypeOf(item);
    if (array ? proto !== Array.prototype : proto !== Object.prototype && proto !== null) invalid();
    active.add(item);
    const fields = Reflect.ownKeys(item);
    if (array && fields.length !== item.length + 1) invalid();
    append(array ? "[" : "{");
    let index = 0;
    for (const key of fields) {
      if (array && key === "length") continue;
      if (typeof key !== "string" || (array && key !== String(index))) return invalid();
      const descriptor = Object.getOwnPropertyDescriptor(item, key);
      if (!descriptor?.enumerable || !("value" in descriptor)) return invalid();
      if (index++) append(",");
      if (!array) {
        write(key);
        append(":");
      }
      write(descriptor.value);
    }
    append(array ? "]" : "}");
    active.delete(item);
  }

  if (!value || typeof value !== "object" || Array.isArray(value)) invalid();
  write(value);
  return json;
}
