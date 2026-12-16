import { expect, test } from "vitest";
import { readRoute, nextUrl } from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/navigation";

test("restores table, repeated filters and nested catalog from deep links", () => {
  const url = new URL("https://local/x/tables/sources/acme/my%20table?browseFilters=a&browseFilters=b&browsePage=3&browseOpen=x");
  const route = readRoute(url);
  expect(route.table).toBe("my table");
  expect(route.resource).toBe("acme");
  expect(route.search).toMatchObject({browseFilters:["a","b"], browsePage:3, browseOpen:["x"]});
  expect(nextUrl(url, {type:"updateSearch",set:{browseFilters:[]}}).search).toBe("?browsePage=3&browseOpen=x");
});

test("switches provider under current prefix without losing catalog or fragment", () => {
  const url = new URL("https://local/x/tables?browseOpen=x&foreign=1#heading");
  expect(nextUrl(url, {type:"navigate",to:{params:{resource:"acme",table:"my table"},search:{}}}).href)
    .toBe("https://local/x/tables/sources/acme/my%20table?browseOpen=x&foreign=1#heading");
});
