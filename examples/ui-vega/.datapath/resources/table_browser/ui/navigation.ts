import {root} from "../routes.json";

export type TableAction =
  | {type:"updateSearch"; set: object; history?: "push"}
  | {type:"navigate"; to:{route?: string; params:{resource?:string; table:string}; search:object}};

const sourcePath = /\/sources\/([^/]+)\/([^/]+)\/?$/;
export function readRoute(url: URL) {
  const match = url.pathname.match(sourcePath);
  const search = Object.fromEntries(Object.entries(root.search).map(([name, rule]) => {
    const values = url.searchParams.getAll(name);
    if (rule.type === "array") return [name, values];
    const value = values[0];
    if (value === undefined) return [name, rule.default];
    if ("values" in rule && !rule.values.includes(value)) return [name, rule.default];
    if ("maximum" in rule) {
      const n = Number(value);
      return [name, Number.isInteger(n) && n >= rule.minimum && n <= rule.maximum ? n : rule.default];
    }
    return [name,value];
  }));
  return {search, resource: match && decodeURIComponent(match[1]!), table: match && decodeURIComponent(match[2]!)};
}

export function nextUrl(current: URL, action: TableAction) {
  const url = new URL(current.href);
  if (action.type === "navigate") {
    const {resource,table} = action.to.params;
    const prefix = url.pathname.replace(sourcePath, "").replace(/\/$/, "");
    url.pathname = prefix + "/sources/" + encodeURIComponent(resource ?? "") + "/" + encodeURIComponent(table);
  }
  for (const [name,value] of Object.entries(action.type === "navigate" ? action.to.search : action.set)) {
    url.searchParams.delete(name);
    const rule = root.search[name as keyof typeof root.search];
    if (value === rule?.default || value == null) continue;
    for (const item of Array.isArray(value) ? value : [value]) url.searchParams.append(name,String(item));
  }
  return url;
}
