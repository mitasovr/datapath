/** The gateway supplies the mount before the first asset in the entry document. */
export function runtimePrefix(): string {
  const base = typeof document === "undefined" ? "/" :
    document.querySelector("base")?.getAttribute("href") ?? "/";
  if (!/^\/(?:[A-Za-z0-9_-]+\/)*$/.test(base)) throw new Error("Invalid runtime base");
  return base.slice(1, -1);
}

export function runtimePath(path: string): string {
  const prefix = runtimePrefix();
  return prefix ? "/" + prefix + path : path;
}
