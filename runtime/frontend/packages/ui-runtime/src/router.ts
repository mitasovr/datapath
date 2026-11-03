import type { CompiledResource, RouteNode, RouteTree } from "@datapath/contracts";

export interface RuntimeRouteNode extends RouteNode {
  resourceId: string;
  children?: RuntimeRouteNode[];
}

export interface RouteMatch {
  routes: RouteNode[];
  parameters: Record<string, string>;
}

export interface RouterLocation {
  pathname: string;
  search: string;
  hash: string;
}

export interface RouterAdapter {
  getLocation(): RouterLocation;
  subscribe(listener: () => void): () => void;
  notifyLocationChange(): void;
  navigate(url: string, history: "push" | "replace"): void;
}

export const ROUTER_LOCATION_CHANGE_EVENT = "datapath:locationchange";

export function notifyRouterLocationChange(target: Window): void {
  target.dispatchEvent(new Event(ROUTER_LOCATION_CHANGE_EVENT));
}

export type ResourceCatalog = Readonly<Record<string, CompiledResource>>;

export function composeResourceRoutes(
  resource: CompiledResource,
  resources: ResourceCatalog,
): RouteTree {
  if (!resource.routes) {
    throw new Error(`Resource ${JSON.stringify(resource.id)} does not declare routes`);
  }

  function composeNode(
    scope: CompiledResource,
    node: RouteNode,
  ): RuntimeRouteNode {
    let children = (node.children ?? []).map((child) => (
      composeNode(scope, child)
    ));
    return {
      ...node,
      resourceId: scope.id,
      children,
    };
  }

  return {
    version: 1,
    root: composeNode(resource, resource.routes.root),
  };
}

function decodePathname(pathname: string): string[] | null {
  try {
    return pathname
      .split("/")
      .filter(Boolean)
      .map((segment) => decodeURIComponent(segment));
  } catch {
    return null;
  }
}

function dynamicSegmentCount(route: RouteNode): number {
  return (route.path ?? "")
    .split("/")
    .filter((segment) => segment.startsWith(":"))
    .length;
}

function matchNode(
  route: RouteNode,
  segments: string[],
  offset: number,
  inheritedParameters: Readonly<Record<string, string>>,
): RouteMatch | null {
  if (route.index) {
    return offset === segments.length
      ? { routes: [route], parameters: { ...inheritedParameters } }
      : null;
  }

  let nextOffset = offset;
  const parameters = { ...inheritedParameters };
  for (const pattern of route.path?.split("/") ?? []) {
    const segment = segments[nextOffset];
    if (segment === undefined) return null;
    if (pattern.startsWith(":")) {
      parameters[pattern.slice(1)] = segment;
    } else if (pattern !== segment) {
      return null;
    }
    nextOffset += 1;
  }

  const children = [...(route.children ?? [])].sort((left, right) => {
    if (left.index !== right.index) return left.index ? -1 : 1;
    return dynamicSegmentCount(left) - dynamicSegmentCount(right);
  });
  for (const child of children) {
    const childMatch = matchNode(child, segments, nextOffset, parameters);
    if (childMatch) {
      return {
        routes: [route, ...childMatch.routes],
        parameters: childMatch.parameters,
      };
    }
  }

  return nextOffset === segments.length
    ? { routes: [route], parameters }
    : null;
}

export function matchRouteTree(tree: RouteTree, pathname: string): RouteMatch | null {
  const segments = decodePathname(pathname);
  return segments ? matchNode(tree.root, segments, 0, {}) : null;
}

export function createBrowserRouterAdapter(target: Window): RouterAdapter {
  let currentKey: string | undefined;
  let currentLocation: RouterLocation | undefined;
  const getLocation = () => {
    const { pathname, search, hash } = target.location;
    const key = `${pathname}\0${search}\0${hash}`;
    if (key !== currentKey) {
      currentKey = key;
      currentLocation = { pathname, search, hash };
    }
    return currentLocation!;
  };
  return {
    getLocation,
    subscribe(listener) {
      target.addEventListener("popstate", listener);
      target.addEventListener("hashchange", listener);
      target.addEventListener(ROUTER_LOCATION_CHANGE_EVENT, listener);
      return () => {
        target.removeEventListener("popstate", listener);
        target.removeEventListener("hashchange", listener);
        target.removeEventListener(ROUTER_LOCATION_CHANGE_EVENT, listener);
      };
    },
    notifyLocationChange() {
      notifyRouterLocationChange(target);
    },
    navigate(url, history) {
      const method = history === "replace" ? "replaceState" : "pushState";
      target.history[method](null, "", url);
      notifyRouterLocationChange(target);
    },
  };
}
