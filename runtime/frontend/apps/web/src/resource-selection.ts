import {
  notifyRouterLocationChange,
  ROUTER_LOCATION_CHANGE_EVENT,
  type RouterAdapter,
  type RouterLocation,
} from "@datapath/ui-runtime";

export interface RuntimeResourceEntry {
  id: string;
  label: string;
  file: string;
  prefix: string;
  isDefault: boolean;
}

export interface RuntimeIndex {
  graphqlResources?: Record<string, { id: string; scope: string }>;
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

export function createProjectRouterAdapter(
  target: Window,
  index: RuntimeIndex,
  currentEntry: RuntimeResourceEntry,
): RouterAdapter {
  let currentKey: string | undefined;
  let currentLocation: RouterLocation | undefined;
  const getLocation = () => {
    const pathname = resolveProjectLocation(
      new URL(target.location.href), index,
    ).internalPath;
    const { search, hash } = target.location;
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
    navigate(internalUrl, history) {
      const method = history === "replace" ? "replaceState" : "pushState";
      target.history[method](null, "", projectUrl(currentEntry, internalUrl));
      notifyRouterLocationChange(target);
    },
  };
}
