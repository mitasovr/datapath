import type { CompiledResource, RouteNode, RouteTree } from "@datapath/contracts";
import type { ActionHandler, MaterializedAction } from "./actions.js";
import {
  matchRouteTree,
  type ResourceCatalog,
  type RouterAdapter,
  type RuntimeRouteNode,
} from "./router.js";
import { composeSearchParameterDeclarations, writeSearchParameters } from "./search-params.js";

export class NavigationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NavigationError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function findRouteChains(
  route: RouteNode,
  predicate: (route: RouteNode) => boolean,
  ancestors: RouteNode[] = [],
): RouteNode[][] {
  const chain = [...ancestors, route];
  const matches = predicate(route) ? [chain] : [];
  for (const child of route.children ?? []) {
    matches.push(...findRouteChains(child, predicate, chain));
  }
  return matches;
}

function pathParameters(chain: RouteNode[]): string[] {
  return chain.flatMap((route) => (route.path ?? "")
    .split("/")
    .filter((segment) => segment.startsWith(":"))
    .map((segment) => segment.slice(1)));
}

function pathParameterValue(name: string, value: unknown): string {
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  throw new NavigationError(`Path parameter ${JSON.stringify(name)} must be a scalar value`);
}

function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value).sort().map((key) => (
      `${JSON.stringify(key)}:${canonicalJson(value[key])}`
    )).join(",")}}`;
  }
  const serialized = JSON.stringify(value);
  if (serialized === undefined) {
    throw new NavigationError("Search parameters must contain JSON values");
  }
  return serialized;
}

function searchValue(value: unknown): string {
  if (value === null) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return canonicalJson(value);
}

function buildNavigateUrl(
  tree: RouteTree,
  routeId: string,
  params: Record<string, unknown>,
  search: Record<string, unknown>,
  hash: string | undefined,
  scope?: NavigationScope,
  baseSearch = new URLSearchParams(),
  baseHash = "",
): string {
  const targetResourceId = scope?.resource.id;
  const targetRouteId = routeId;

  let chains = findRouteChains(tree.root, (candidate) => {
    if (candidate.id !== targetRouteId) return false;
    if (!scope) return true;
    const runtime = candidate as RuntimeRouteNode;
    if (runtime.resourceId !== targetResourceId) return false;
    return true;
  });
  const occurrences = new Map<string, RouteNode[]>();
  for (const chain of chains) {
    occurrences.set(
      chain.map((item) => item.id).join("\0"),
      chain,
    );
  }
  chains = [...occurrences.values()];
  if (chains.length === 0) {
    throw new NavigationError(`Unknown route: ${JSON.stringify(routeId)}`);
  }
  if (chains.length > 1) {
    throw new NavigationError(`Route is ambiguous: ${JSON.stringify(routeId)}`);
  }
  const chain = chains[0]!;

  const required = pathParameters(chain);
  const requiredSet = new Set(required);
  const missing = [...requiredSet].filter((name) => !Object.hasOwn(params, name));
  if (missing.length > 0) {
    throw new NavigationError(`Missing path parameter: ${JSON.stringify(missing[0])}`);
  }
  const extra = Object.keys(params).filter((name) => !requiredSet.has(name)).sort();
  if (extra.length > 0) {
    throw new NavigationError(`Unexpected path parameter: ${JSON.stringify(extra[0])}`);
  }

  const segments = chain.flatMap((route) => (route.path ?? "").split("/").filter(Boolean))
    .map((segment) => segment.startsWith(":")
      ? encodeURIComponent(pathParameterValue(segment.slice(1), params[segment.slice(1)]))
      : segment);
  const pathname = `/${segments.join("/")}`;
  const resolved = matchRouteTree(tree, pathname);
  const resolvedTarget = resolved?.routes.find((route) => {
    if (route.id !== targetRouteId) return false;
    if (!scope) return true;
    const runtime = route as RuntimeRouteNode;
    const expected = chain.at(-1) as RuntimeRouteNode;
    return runtime.resourceId === expected.resourceId;
  });
  if (!resolved || !resolvedTarget) {
    throw new NavigationError(
      `Route ${JSON.stringify(routeId)} does not resolve from generated path ${JSON.stringify(pathname)}`,
    );
  }

  const declarations = composeSearchParameterDeclarations(resolved.routes);
  let query = new URLSearchParams(baseSearch);
  for (const key of Object.keys(search).sort()) {
    const declaration = Object.hasOwn(declarations, key) ? declarations[key] : undefined;
    const value = search[key];
    if (declaration?.type === "array" && Array.isArray(value)) {
      query = writeSearchParameters({ [key]: declaration }, { [key]: value }, query);
    } else {
      query.delete(key);
      query.set(key, searchValue(value));
    }
  }
  const serializedSearch = query.toString();
  const suffix = hash === undefined
    ? baseHash
    : (hash ? `#${encodeURIComponent(hash)}` : "");
  return `${serializedSearch ? `${pathname}?${serializedSearch}` : pathname}${suffix}`;
}

interface NavigateTarget {
  history: "push" | "replace";
  hash?: string;
  params: Record<string, unknown>;
  resource?: string;
  route?: string;
  search: Record<string, unknown>;
}

function readNavigateAction(action: MaterializedAction): NavigateTarget {
  if (action.type !== "navigate" || !isRecord(action.to)) {
    throw new NavigationError("Navigate action must contain an object in to");
  }
  const route = action.to.route;
  const resource = action.to.resource;
  if (route !== undefined && (typeof route !== "string" || !route)) {
    throw new NavigationError("Navigate action to.route must be a non-empty string");
  }
  if (resource !== undefined && (typeof resource !== "string" || !resource)) {
    throw new NavigationError("Navigate action to.resource must be a non-empty string");
  }
  if (route === undefined && resource === undefined) {
    throw new NavigationError("Navigate action must contain to.route or to.resource");
  }
  const params = action.to.params ?? {};
  const search = action.to.search ?? {};
  const historyValue = action.to.history ?? "push";
  const hash = action.to.hash;
  if (!isRecord(params) || !isRecord(search)) {
    throw new NavigationError("Navigate action params and search must be objects");
  }
  if (historyValue !== "push" && historyValue !== "replace") {
    throw new NavigationError("Navigate action history must be push or replace");
  }
  if (hash !== undefined && typeof hash !== "string") {
    throw new NavigationError("Navigate action hash must be a string");
  }
  return { hash, history: historyValue, params, resource, route, search };
}

export interface NavigationScope {
  resource: CompiledResource;
  resources: ResourceCatalog;
  navigateResource?: (
    resourceId: string,
    internalUrl: string,
    history: "push" | "replace",
  ) => void;
}

export function createNavigateActionHandler(
  tree: RouteTree | undefined,
  router: RouterAdapter,
  scope?: NavigationScope,
): ActionHandler {
  return async (action) => {
    if (!tree) throw new NavigationError("Current resource does not declare a route tree");
    const target = readNavigateAction(action);
    const location = router.getLocation();
    const baseSearch = new URLSearchParams(location.search);
    if (target.resource !== undefined) {
      const targetResource = scope?.resources[target.resource];
      if (!targetResource) {
        throw new NavigationError(`Unknown resource: ${JSON.stringify(target.resource)}`);
      }
      if (!scope?.navigateResource) {
        throw new NavigationError("Project resource navigation is unavailable");
      }
      const url = target.route === undefined
        ? buildNavigateUrl(
          { version: 1, root: { id: "root" } },
          "root",
          target.params,
          target.search,
          target.hash,
          undefined,
          baseSearch,
          location.hash,
        )
        : buildNavigateUrl(
          targetResource.routes ?? { version: 1, root: { id: "root" } },
          target.route,
          target.params,
          target.search,
          target.hash,
          undefined,
          baseSearch,
          location.hash,
        );
      scope.navigateResource(target.resource, url, target.history);
      return;
    }
    if (target.route === undefined) {
      throw new NavigationError("Navigate action to.route is required for local navigation");
    }
    const url = buildNavigateUrl(
      tree,
      target.route,
      target.params,
      target.search,
      target.hash,
      scope,
      baseSearch,
      location.hash,
    );
    router.navigate(url, target.history);
  };
}
