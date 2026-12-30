export type TableAction =
  | {type:"updateSearch"; set: object; history?: "push"}
  | {type:"navigate"; to:{params:{resource?:string; table:string}; search:object}};

export const pageSizes = ["2", "5", "10", "25", "50", "100"];
export const tableDefaults = {
  browseSort: "row_id", browseDirection: "asc", browseOrder: [], browseFilters: [], hiddenColumn: [], column: [],
  browsePage: 0, pageSize: "25", record: "", rawRow: "", filterRecord: "", filterColumn: "", filterValue: "",
  pageSort: "", pageDirection: "", pageFilter: "", pageSizeAtNavigation: "", pageFilterColumn: "", pageFilterValue: "",
  layout: "physical", pivotRow: "", pivotField: "", pivotVersion: "", pivotValue: "", pivotOrder: [],
};

// Expanded catalog branches survive switching tables.
const defaults = {...tableDefaults, browseOpen: []};
const choices: Partial<Record<string, string[]>> = {
  browseDirection: ["asc", "desc"], pageSize: pageSizes, layout: ["physical", "wide"],
};

export function readRoute(url: URL, path: string) {
  const match = decodeURIComponent(path).match(/^\/sources\/([^/]+)\/([^/]+)\/?$/);
  const search = Object.fromEntries(Object.entries(defaults).map(([name, fallback]) => {
    if (Array.isArray(fallback)) return [name, url.searchParams.getAll(name)];
    const value = url.searchParams.get(name);
    if (value === null || choices[name]?.includes(value) === false) return [name, fallback];
    if (name === "browsePage") {
      const n = Number(value);
      return [name, Number.isInteger(n) && n >= 0 && n <= 2147483647 ? n : fallback];
    }
    return [name, value];
  }));
  return {search, path, resource: match && match[1]!, table: match && match[2]!};
}

export function nextUrl(current: URL, path: string, action: TableAction) {
  const url = new URL(current.href);
  if (action.type === "navigate") {
    const {resource, table} = action.to.params;
    const prefix = path === "/" ? url.pathname.replace(/\/$/, "") : url.pathname.slice(0, -path.length);
    url.pathname = prefix + "/sources/" + encodeURIComponent(resource ?? "") + "/" + encodeURIComponent(table);
  }
  for (const [name,value] of Object.entries(action.type === "navigate" ? action.to.search : action.set)) {
    url.searchParams.delete(name);
    if (value === defaults[name as keyof typeof defaults] || value == null) continue;
    for (const item of Array.isArray(value) ? value : [value]) url.searchParams.append(name,String(item));
  }
  return url;
}
