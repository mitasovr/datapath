import type { CompiledResource, RouteNode, RouteTree } from "@datapath/contracts";

export interface RuntimeRouteNode extends RouteNode {
  resourceId: string;
  mountPath: string[];
  children?: RuntimeRouteNode[];
}

export interface RouteMatch {
  routes: RouteNode[];
  parameters: Record<string, string>;
}

export interface RouterAdapter {
  getPathname(): string;
  subscribe(listener: () => void): () => void;
  navigate(url: string, history: "push" | "replace"): void;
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
    mountPath: string[],
    resourceStack: string[],
  ): RuntimeRouteNode {
    let children = (node.children ?? []).map((child) => (
      composeNode(scope, child, mountPath, resourceStack)
    ));
    if (node.mount) {
      const targetId = scope.dependencies?.[node.mount.dependency];
      if (!targetId) {
        throw new Error(
          `Resource ${JSON.stringify(scope.id)} mount ${JSON.stringify(node.id)} `
          + `references unknown dependency ${JSON.stringify(node.mount.dependency)}`,
        );
      }
      const target = resources[targetId];
      if (!target?.routes) {
        throw new Error(
          `Mounted resource ${JSON.stringify(targetId)} is unavailable or has no route tree`,
        );
      }
      if (resourceStack.includes(targetId)) {
        throw new Error(`Resource mount cycle: ${[...resourceStack, targetId].join(" -> ")}`);
      }
      children = [composeNode(
        target,
        target.routes.root,
        [...mountPath, node.id],
        [...resourceStack, targetId],
      )];
    }
    return {
      ...node,
      resourceId: scope.id,
      mountPath: [...mountPath],
      children,
    };
  }

  return {
    version: 1,
    root: composeNode(resource, resource.routes.root, [], [resource.id]),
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
  return {
    getPathname: () => target.location.pathname,
    subscribe(listener) {
      target.addEventListener("popstate", listener);
      return () => target.removeEventListener("popstate", listener);
    },
    navigate(url, history) {
      const method = history === "replace" ? "replaceState" : "pushState";
      target.history[method](null, "", url);
      target.dispatchEvent(new Event("popstate"));
    },
  };
}
