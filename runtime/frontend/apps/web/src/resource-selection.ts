import { resourcePath, resourceURL, type SlotRegistry } from "@datapath/ui-runtime";

export interface RuntimeResourceEntry {
  id: string;
  label: string;
  file: string;
  prefix?: string;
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

/** Keep dependency bundles available for slots. Only the root has a page URL. */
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
    if (!ids.includes(entry.id) || (entry.isDefault !== root && !(legacy && entry.isDefault === undefined))) {
      throw new Error("Invalid application route");
    }
    if (root) {
      if (entry.prefix !== "" && !(legacy && entry.prefix === undefined)) throw new Error("Invalid root prefix");
      return {...entry, isDefault:true, prefix:base};
    }
    // Older application snapshots used the dependency ID as a prefix. Discard it.
    const {prefix, ...provider} = entry;
    if (prefix !== undefined && (prefix !== entry.id || /^(api|assets|graphql|health|runtime)$/.test(prefix))) {
      throw new Error("Invalid dependency prefix");
    }
    return provider;
  });
  return {...index, resources};
}

export interface ProjectLocation {
  entry: RuntimeResourceEntry & {prefix: string};
  internalPath: string;
}

export function resolveProjectLocation(url: URL, index: RuntimeIndex): ProjectLocation {
  if (url.searchParams.has("resource")) throw new Error("Reserved query parameter: resource");
  const entry = index.resources.find(item => item.id === index.defaultResource);
  if (!entry?.isDefault || entry.prefix === undefined || (!index.applicationIds && index.resources.length !== 1)) {
    throw new Error("Invalid application root");
  }
  const {prefix} = entry;
  if (!resourceURL(url.href, url.href, prefix)) {
    throw new Error("Outside the resource route");
  }
  return {entry:{...entry, prefix}, internalPath:resourcePath(url.pathname, prefix)};
}
