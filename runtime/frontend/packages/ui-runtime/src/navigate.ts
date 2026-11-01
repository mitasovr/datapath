import type { CompiledResource, RouteNode, RouteTree } from "@datapath/contracts";
import type { ActionHandler, MaterializedAction } from "./actions.js";
import {
  matchRouteTree,
  type ResourceCatalog,
  type RouterAdapter,
  type RuntimeRouteNode,
} from "./router.js";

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
  scope?: NavigationScope,
  dependency?: string,
  mount?: string,
): string {
  let targetResourceId = scope?.resource.id;
  let targetMountPath = scope?.mountPath ?? [];
  let targetRouteId = routeId;

  if (dependency) {
    if (!scope) throw new NavigationError("Dependency navigation requires a resource scope");
    targetResourceId = scope.resource.dependencies?.[dependency];
    if (!targetResourceId) {
      throw new NavigationError(`Unknown dependency: ${JSON.stringify(dependency)}`);
    }
    const targetResource = scope.resources[targetResourceId];
    targetRouteId = targetResource?.routeExports?.[routeId] ?? "";
    if (!targetRouteId) {
      throw new NavigationError(
        `Unknown route export ${JSON.stringify(routeId)} on dependency ${JSON.stringify(dependency)}`,
      );
    }
  }

  let chains = findRouteChains(tree.root, (candidate) => {
    if (candidate.id !== targetRouteId) return false;
    if (!scope) return true;
    const runtime = candidate as RuntimeRouteNode;
    if (runtime.resourceId !== targetResourceId) return false;
    if (!dependency) {
      return runtime.mountPath.join("\0") === targetMountPath.join("\0");
    }
    if (runtime.mountPath.length !== targetMountPath.length + 1) return false;
    if (!runtime.mountPath.slice(0, -1).every((value, index) => value === targetMountPath[index])) {
      return false;
    }
    return mount === undefined || runtime.mountPath.at(-1) === mount;
  });
  const occurrences = new Map<string, RouteNode[]>();
  for (const chain of chains) {
    const runtime = chain.at(-1) as RuntimeRouteNode | undefined;
    occurrences.set(
      runtime?.mountPath?.join("\0") ?? chain.map((item) => item.id).join("\0"),
      chain,
    );
  }
  chains = [...occurrences.values()];
  if (chains.length === 0) {
    if (mount) throw new NavigationError(`Unknown mount: ${JSON.stringify(mount)}`);
    throw new NavigationError(`Unknown route: ${JSON.stringify(routeId)}`);
  }
  if (chains.length > 1) {
    throw new NavigationError(
      `Dependency ${JSON.stringify(dependency)} has multiple mounts; specify to.mount`,
    );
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
    return runtime.resourceId === expected.resourceId
      && runtime.mountPath?.join("\0") === expected.mountPath?.join("\0");
  });
  if (!resolvedTarget) {
    throw new NavigationError(
      `Route ${JSON.stringify(routeId)} does not resolve from generated path ${JSON.stringify(pathname)}`,
    );
  }

  const query = new URLSearchParams();
  for (const key of Object.keys(search).sort()) {
    query.set(key, searchValue(search[key]));
  }
  const serializedSearch = query.toString();
  return serializedSearch ? `${pathname}?${serializedSearch}` : pathname;
}

interface NavigateTarget {
  dependency?: string;
  history: "push" | "replace";
  mount?: string;
  params: Record<string, unknown>;
  route: string;
  search: Record<string, unknown>;
}

function readNavigateAction(action: MaterializedAction): NavigateTarget {
  if (action.type !== "navigate" || !isRecord(action.to)) {
    throw new NavigationError("Navigate action must contain an object in to");
  }
  const route = action.to.route;
  if (typeof route !== "string" || !route) {
    throw new NavigationError("Navigate action to.route must be a non-empty string");
  }
  const params = action.to.params ?? {};
  const search = action.to.search ?? {};
  const historyValue = action.to.history ?? "push";
  if (!isRecord(params) || !isRecord(search)) {
    throw new NavigationError("Navigate action params and search must be objects");
  }
  if (historyValue !== "push" && historyValue !== "replace") {
    throw new NavigationError("Navigate action history must be push or replace");
  }
  const dependency = action.to.dependency;
  const mount = action.to.mount;
  if (dependency !== undefined && (typeof dependency !== "string" || !dependency)) {
    throw new NavigationError("Navigate action to.dependency must be a non-empty string");
  }
  if (mount !== undefined && (typeof mount !== "string" || !mount)) {
    throw new NavigationError("Navigate action to.mount must be a non-empty string");
  }
  if (mount !== undefined && dependency === undefined) {
    throw new NavigationError("Navigate action to.mount requires to.dependency");
  }
  return { dependency, history: historyValue, mount, params, route, search };
}

export interface NavigationScope {
  resource: CompiledResource;
  resources: ResourceCatalog;
  mountPath: string[];
}

export function createNavigateActionHandler(
  tree: RouteTree | undefined,
  router: RouterAdapter,
  scope?: NavigationScope,
): ActionHandler {
  return async (action) => {
    if (!tree) throw new NavigationError("Current resource does not declare a route tree");
    const target = readNavigateAction(action);
    const url = buildNavigateUrl(
      tree,
      target.route,
      target.params,
      target.search,
      scope,
      target.dependency,
      target.mount,
    );
    router.navigate(url, target.history);
  };
}
