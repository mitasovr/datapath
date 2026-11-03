import type {
  RouteNode,
  SearchParameterDeclaration,
  SearchParameterDeclarations,
  SearchScalarParameterDeclaration,
} from "@datapath/contracts";

export interface ParsedSearchParameters {
  values: Record<string, unknown>;
  invalid: string[];
}

function defaultValue(declaration: SearchParameterDeclaration): unknown {
  return declaration.default;
}

function parseScalar(
  declaration: SearchScalarParameterDeclaration,
  value: string,
): unknown | undefined {
  if (declaration.type === "string") {
    return value === "" && declaration.allowEmpty === false ? undefined : value;
  }
  if (declaration.type === "enum") {
    return declaration.values.includes(value) ? value : undefined;
  }
  if (declaration.type === "boolean") {
    if (value === "true") return true;
    if (value === "false") return false;
    return undefined;
  }
  if (!/^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(value)) return undefined;
  const parsed = Number(value);
  if (declaration.type === "integer" && !Number.isInteger(parsed)) return undefined;
  if (declaration.minimum !== undefined && parsed < declaration.minimum) return undefined;
  if (declaration.maximum !== undefined && parsed > declaration.maximum) return undefined;
  return parsed;
}

export function parseSearchParameters(
  declarations: SearchParameterDeclarations,
  search: URLSearchParams,
): ParsedSearchParameters {
  const values: Record<string, unknown> = {};
  const invalid: string[] = [];
  for (const [name, declaration] of Object.entries(declarations)) {
    const encoded = search.getAll(name);
    if (encoded.length === 0) {
      const fallback = defaultValue(declaration);
      if (fallback !== undefined) values[name] = fallback;
      continue;
    }
    let parsed: unknown;
    if (declaration.type === "array") {
      const items = encoded.map((value) => parseScalar(declaration.items, value));
      parsed = items.every((value) => value !== undefined) ? items : undefined;
    } else {
      parsed = encoded.length === 1 ? parseScalar(declaration, encoded[0]!) : undefined;
    }
    if (parsed === undefined) {
      invalid.push(name);
      const fallback = defaultValue(declaration);
      if (fallback !== undefined) values[name] = fallback;
    } else {
      values[name] = parsed;
    }
  }
  return { values, invalid };
}

function encodeScalar(value: unknown): string {
  if (typeof value !== "string" && typeof value !== "number" && typeof value !== "boolean") {
    throw new TypeError("Search parameter values must be scalar values");
  }
  return String(value);
}

function encodeDeclaredScalar(
  name: string,
  declaration: SearchScalarParameterDeclaration,
  value: unknown,
): string {
  const encoded = encodeScalar(value);
  if (parseScalar(declaration, encoded) === undefined) {
    throw new TypeError(`Search parameter ${name} has an invalid value`);
  }
  return encoded;
}

export function writeSearchParameters(
  declarations: SearchParameterDeclarations,
  values: Readonly<Record<string, unknown>>,
  base = new URLSearchParams(),
): URLSearchParams {
  const result = new URLSearchParams(base);
  for (const name of Object.keys(declarations)) {
    result.delete(name);
    if (!Object.hasOwn(values, name) || values[name] === undefined) continue;
    const declaration = declarations[name]!;
    const value = values[name];
    if (declaration.type === "array") {
      if (!Array.isArray(value)) throw new TypeError(`Search parameter ${name} must be an array`);
      for (const item of value) {
        result.append(name, encodeDeclaredScalar(name, declaration.items, item));
      }
    } else {
      result.append(name, encodeDeclaredScalar(name, declaration, value));
    }
  }
  return result;
}

export function composeSearchParameterDeclarations(
  routes: readonly RouteNode[],
): SearchParameterDeclarations {
  const result: SearchParameterDeclarations = {};
  for (const route of routes) {
    for (const [name, declaration] of Object.entries(route.search ?? {})) {
      if (Object.hasOwn(result, name)) {
        throw new Error(`Route ${JSON.stringify(route.id)} redeclares search parameter ${JSON.stringify(name)}`);
      }
      result[name] = declaration;
    }
  }
  return result;
}
