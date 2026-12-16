import {expect, test} from "vitest";
import {providersFor} from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/providers";

test("constructs queries only for explicitly granted table providers", () => {
  expect(providersFor([])).toEqual([]);
  const providers = providersFor(["a__db__secret","other__db__browse_table","personal_budget__budget__browse_table"]);
  expect(providers.map(p => p.id)).toEqual(["other","personal_budget"]);
  expect(providers[0]?.document).toContain("Other__Db__BrowseTableBoolExp");
  expect(providers[1]?.rowCellsDocument).toContain("row_cells");
  expect(providers[1]?.document).toContain("PersonalBudget__Budget__BrowseTableOrderBy");
});
