export interface RuntimeResourceEntry {
  id: string;
  label: string;
  file: string;
  prefix: string;
  isDefault: boolean;
}

export interface RuntimeIndex {
  defaultResource: string;
  resources: RuntimeResourceEntry[];
}

export interface ProjectLocation {
  entry: RuntimeResourceEntry;
  internalPath: string;
  canonicalUrl?: string;
}

function prefixedPath(prefix: string, internalPath = "/"): string {
  const suffix = internalPath === "/" ? "" : internalPath;
  return `/${prefix}${suffix}`;
}

export function resolveProjectLocation(url: URL, index: RuntimeIndex): ProjectLocation {
  const legacyResource = url.searchParams.get("resource");
  if (legacyResource !== null) {
    const entry = index.resources.find((candidate) => candidate.id === legacyResource);
    if (!entry) throw new Error(`Unknown runtime resource: ${legacyResource}`);
    const search = new URLSearchParams(url.searchParams);
    search.delete("resource");
    const query = search.toString();
    return {
      entry,
      internalPath: "/",
      canonicalUrl: `${prefixedPath(entry.prefix)}${query ? `?${query}` : ""}${url.hash}`,
    };
  }

  if (url.pathname === "/") {
    const entry = index.resources.find((candidate) => candidate.id === index.defaultResource);
    if (!entry) throw new Error(`Unknown default runtime resource: ${index.defaultResource}`);
    return {
      entry,
      internalPath: "/",
      canonicalUrl: `${prefixedPath(entry.prefix)}${url.search}${url.hash}`,
    };
  }

  const entry = index.resources.find((candidate) => (
    url.pathname === `/${candidate.prefix}`
    || url.pathname.startsWith(`/${candidate.prefix}/`)
  ));
  if (!entry) throw new Error(`Unknown resource prefix: ${url.pathname}`);
  const internalPath = url.pathname.slice(entry.prefix.length + 1) || "/";
  return { entry, internalPath };
}

export function projectUrl(
  entry: Pick<RuntimeResourceEntry, "prefix">,
  internalUrl: string,
): string {
  const url = new URL(internalUrl, "https://datapath.invalid");
  return `${prefixedPath(entry.prefix, url.pathname)}${url.search}${url.hash}`;
}
