export type Navigate = (from: string, href: string, mode: "push" | "replace") => void;

// This function runs on both sides. Only the host's decision grants navigation.
export function resourceURL(value: string, base: string, prefix: string): string | undefined {
  if (!prefix || typeof value !== "string" || value.length > 16384) return;
  try {
    const url = new URL(value, base);
    const root = "/" + prefix;
    if (!["http:", "https:"].includes(url.protocol) || url.origin !== new URL(base).origin ||
        url.username || url.password || url.searchParams.has("resource") ||
        (url.pathname !== root && !url.pathname.startsWith(root + "/")) ||
        /%(?:2f|5c|25|00)/i.test(url.pathname)) return;
    return url.href;
  } catch { return; }
}

// Application handlers are open-ended. Never dispatch script, document or browser-internal URLs.
const blockedProtocols = new Set([
  "javascript:", "vbscript:", "data:", "blob:", "filesystem:", "about:", "view-source:",
  "chrome:", "chrome-extension:", "edge:", "moz-extension:", "resource:", "devtools:",
]);

// Host-only anchor policy. Worker navigation always uses resourceURL directly.
export function resourceLinkURL(value: string, base: string, prefix: string, registered: readonly string[]) {
  if (!prefix || typeof value !== "string" || value.length > 16384 || /[\u0000-\u001f\u007f]/.test(value)) return;
  const input = value.trim();
  const absolute = /^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(input);
  try {
    const url = new URL(input, base);
    if (url.username || url.password || blockedProtocols.has(url.protocol)) return;
    if (url.origin !== new URL(base).origin) {
      return absolute ? {external: url.href} : undefined;
    }
    // Even an explicit same-origin URL must respect the resource routing boundary.
    const match = registered.find(name => url.pathname === "/" + name || url.pathname === "/" + name + "/");
    const local = resourceURL(input, base, match ?? prefix);
    return local && absolute ? {external: local} : local;
  } catch { return; }
}

export function installLocation(target: Window, initial: string, prefix: string, send: Navigate) {
  let current = new URL(initial);
  let state: unknown = null;
  const location = target.location ?? {} as Location;
  const history = target.history ?? {} as History;

  function apply(href: string, pop: boolean, hash: boolean) {
    const previous = current;
    current = new URL(href);
    if (pop) target.dispatchEvent(new Event("popstate"));
    if (hash && previous.hash !== current.hash) {
      const event = new Event("hashchange");
      Object.assign(event, { oldURL: previous.href, newURL: href });
      target.dispatchEvent(event);
    }
  }

  function navigate(value: string, mode: "push" | "replace", historyOnly = false, data: unknown = null) {
    const from = current.href;
    const href = resourceURL(String(value), from, prefix);
    if (!href) throw new Error("Navigation outside resource");
    state = data;
    send(from, href, mode);
    apply(href, false, !historyOnly);
  }

  for (const key of ["href","protocol","host","hostname","port","pathname","search","hash"] as const) {
    Object.defineProperty(location, key, {
      enumerable: true, get: () => current[key],
      set(value: string) {
        const next = new URL(current.href);
        next[key] = value;
        if (next.href !== current.href) navigate(next.href, "push");
      },
    });
  }
  Object.defineProperties(location, {
    origin: {get: () => current.origin},
    toString: {value: () => current.href},
    assign: {value: (value: string) => navigate(value, "push")},
    replace: {value: (value: string) => navigate(value, "replace")},
    reload: {value: () => { throw new Error("Worker reload is unsupported"); }},
  });
  Object.defineProperty(target, "location", {
    get: () => location, set: (value: string) => location.assign(value),
  });
  Object.defineProperty(target, "history", {value: history});
  Object.defineProperties(history, {
    state: {get: () => state},
    pushState: {value: (data: unknown, _: string, url?: string) => navigate(url ?? current.href, "push", true, data)},
    replaceState: {value: (data: unknown, _: string, url?: string) => navigate(url ?? current.href, "replace", true, data)},
  });
  return (href: string) => {
    if (href === current.href || !resourceURL(href, current.href, prefix)) return;
    state = null;
    apply(href, true, true);
  };
}
