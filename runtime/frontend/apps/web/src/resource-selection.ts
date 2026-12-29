import {
  notifyRouterLocationChange,
  resourceURL,
  ROUTER_LOCATION_CHANGE_EVENT,
  type RouterAdapter,
  type RouterLocation,
  type SlotRegistry,
} from "@datapath/ui-runtime";

export interface RuntimeResourceEntry {
  id: string;
  label: string;
  file: string;
  prefix: string;
  isDefault: boolean;
  restConnections?: boolean;
}

export interface RuntimeIndex {
  graphqlResources?: Record<string, { id: string; scope: string }>;
  /** Exact names and UI resource IDs. Membership does not determine fill order. */
  slotRegistry?: SlotRegistry;
  applicationIds?: string[];
  defaultResource: string;
  resources: RuntimeResourceEntry[];
}

/** Only UI entries get a route. Backend-only owners still belong to the application. */
export function mountApplication(index: RuntimeIndex, base: string): RuntimeIndex {
  const legacy = index.applicationIds === undefined;
  const ids = legacy ? [index.defaultResource] : index.applicationIds;
  const visible = new Set(index.resources.map(entry => entry.id));
  if (!Array.isArray(ids) || ids.some(id => typeof id !== "string" || !/^[a-z][a-z0-9_]*$/.test(id)) ||
      new Set(ids).size !== ids.length || (legacy && index.resources.length !== 1) ||
      !visible.has(index.defaultResource) || visible.size !== index.resources.length ||
      Object.entries(index.graphqlResources ?? {}).some(([prefix, owner]) =>
        !ids.includes(owner.id) || !/^[A-Za-z][_0-9A-Za-z]*$/.test(owner.scope) ||
        !prefix.endsWith(`__${owner.scope}__`) || !/^[a-z][a-z0-9_]*$/.test(prefix.slice(0, -owner.scope.length - 4)))) {
    throw new Error("Invalid application membership");
  }
  const resources = index.resources.map(entry => {
    const root = entry.id === index.defaultResource;
    const prefix = root ? "" : entry.id;
    if (!ids.includes(entry.id) || /^(api|assets|graphql|health|runtime)$/.test(prefix) ||
        (entry.prefix !== prefix && !(legacy && entry.prefix === undefined)) ||
        (entry.isDefault !== root && !(legacy && entry.isDefault === undefined))) {
      throw new Error("Invalid application route");
    }
    return {...entry, isDefault: root, prefix: [base, prefix].filter(Boolean).join("/")};
  });
  return {...index, resources};
}

export function applicationRoutes(index: RuntimeIndex) {
  const root = index.resources.find(entry => entry.id === index.defaultResource);
  if (!root || (!index.applicationIds && index.resources.length !== 1)) {
    throw new Error("Invalid application root");
  }
  return {base: root.prefix, dependencies: index.resources.filter(entry => entry !== root).map(entry => entry.id)};
}

export interface ProjectLocation {
  entry: RuntimeResourceEntry;
  internalPath: string;
}

function prefixedPath(prefix: string, internalPath = "/"): string {
  return (prefix ? "/" + prefix : "") + internalPath;
}

export function resolveProjectLocation(url: URL, index: RuntimeIndex): ProjectLocation {
  if (url.searchParams.has("resource")) throw new Error("Reserved query parameter: resource");
  const routes = applicationRoutes(index);
  const segment = url.pathname.slice(prefixedPath(routes.base).length).split("/")[0]!;
  const id = routes.dependencies.includes(segment) ? segment : index.defaultResource;
  const entry = index.resources.find(item => item.id === id)!;
  if (!resourceURL(url.href, url.href, entry.prefix, entry.isDefault ? routes.dependencies : [])) {
    throw new Error("Outside the resource route");
  }
  return { entry, internalPath: url.pathname.slice(prefixedPath(entry.prefix, "").length) || "/" };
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
      const path = projectUrl(currentEntry, internalUrl);
      if (resolveProjectLocation(new URL(path, target.location.href), index).entry.id !== currentEntry.id) {
        throw new Error("Navigation outside resource");
      }
      target.history[method](null, "", path);
      notifyRouterLocationChange(target);
    },
  };
}
