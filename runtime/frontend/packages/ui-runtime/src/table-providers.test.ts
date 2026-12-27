import {expect, test} from "vitest";
import {providersFor} from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/providers";

test("constructs queries only for explicitly granted table providers", () => {
  expect(providersFor([])).toEqual([]);
  const providers = providersFor(["a__db__secret","other__db__browse_table","supply_chain__stock__browse_table"]);
  expect(providers.map(p => p.id)).toEqual(["other","supply_chain"]);
  expect(providers[0]?.document).toContain("Other__Db__BrowseTableBoolExp");
  expect(providers[1]?.rowCells?.document).toContain("row_cells");
  expect(providers[1]?.document).toContain("SupplyChain__Stock__BrowseTableOrderBy");
});

test("formats any multiword provider without changing its route or GraphQL identifiers", () => {
  const [inventory, other] = providersFor(["north_store__stock__browse_table", "other__db__browse_table"]);
  expect(inventory?.id).toBe("north_store");
  expect(inventory?.label).toBe("North Store");
  expect(inventory?.document).toContain("NorthStore__Stock__BrowseTableBoolExp");
  expect(inventory?.document).toContain("north_store__stock__browse_table(");
  expect(other?.label).toBe("other");
});
