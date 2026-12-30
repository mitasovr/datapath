import { expect, test } from "vitest";
import { readRoute, nextUrl } from "../../../../../examples/basic/table_browser/ui/navigation";

test("restores table, repeated filters and nested catalog from deep links", () => {
  const url = new URL("https://local/x/tables/sources/acme/my%20table?browseFilters=a&browseFilters=b&browsePage=3&browseOpen=x");
  const route = readRoute(url, "/sources/acme/my%20table");
  expect(route.table).toBe("my table");
  expect(route.resource).toBe("acme");
  expect(route.search).toMatchObject({browseFilters:["a","b"], browsePage:3, browseOpen:["x"]});
  expect(nextUrl(url, "/sources/acme/my%20table", {type:"updateSearch",set:{browseFilters:[]}}).search).toBe("?browsePage=3&browseOpen=x");
});

test("switches provider under current prefix without losing catalog or fragment", () => {
  const url = new URL("https://local/x/tables?browseOpen=x&foreign=1#heading");
  expect(nextUrl(url, "/", {type:"navigate",to:{params:{resource:"acme",table:"my table"},search:{}}}).href)
    .toBe("https://local/x/tables/sources/acme/my%20table?browseOpen=x&foreign=1#heading");
});

test("a mount that looks like a table remains intact when selecting a provider", () => {
  const url = new URL("https://local/org/sources/acme/data/?layout=invalid&browsePage=-1&hiddenColumn=a&pivotOrder=b");
  const route = readRoute(url, "/");
  expect(route.table).toBeNull();
  expect(route.search).toMatchObject({layout:"physical", browsePage:0, hiddenColumn:["a"], pivotOrder:["b"]});
  const select = {type:"navigate", to:{params:{resource:"peer",table:"items"},search:{}}} as const;
  const opened = nextUrl(url, "/", select);
  expect(opened.pathname).toBe("/org/sources/acme/data/sources/peer/items");
  expect(nextUrl(opened, "/sources/peer/items", select).href).toBe(opened.href);
});
