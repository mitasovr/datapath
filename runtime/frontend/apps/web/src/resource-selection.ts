import type { CompiledResource } from "@datapath/contracts";

export function canonicalPathForSelectedResource(
  pathname: string,
  requestedResourceId: string | null,
  resource: CompiledResource,
): string | undefined {
  if (pathname !== "/" || requestedResourceId === null) return undefined;
  const rootPath = resource.routes?.root.path;
  if (!rootPath) return undefined;
  const segments = rootPath.split("/");
  if (segments.some((segment) => segment.length === 0 || segment.startsWith(":"))) {
    return undefined;
  }
  return `/${segments.map(encodeURIComponent).join("/")}`;
}
