// @vitest-environment happy-dom
import React from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { cycleTableSort, TableColumnControls, TableFilters } from "../../../../../examples/ui-vega/.datapath/resources/table_browser/ui/table-browser-controls.js";

afterEach(cleanup);

test("cycles descending, ascending and off without changing sort precedence", () => {
  const first = cycleTableSort([], "amount");
  expect(first).toEqual([{ field: "amount", direction: "desc" }]);
  const second = cycleTableSort(first, "currency");
  expect(second).toEqual([...first, { field: "currency", direction: "desc" }]);
  const ascending = cycleTableSort(second, "amount");
  expect(ascending).toEqual([{ field: "amount", direction: "asc" }, second[1]]);
  expect(cycleTableSort(ascending, "amount")).toEqual([second[1]]);
});

test("shows each column's sort direction and priority and collapses independently", () => {
  const onSort = vi.fn();
  const onHide = vi.fn();
  const onShow = vi.fn();
  const sorts = [{ field: "amount", direction: "desc" }, { field: "currency", direction: "asc" }] as const;
  const { rerender } = render(<TableColumnControls label="Currency" columnId="currency" sorts={sorts}
    onSort={onSort} onToggleVisibility={onHide}>Currency</TableColumnControls>);
  const sort = screen.getByRole("button", { name: /Currency.*ascending.*2/ });
  expect(sort.textContent).toContain("↑");
  fireEvent.click(sort);
  fireEvent.click(screen.getByRole("button", { name: "Hide column Currency" }));
  expect(onSort).toHaveBeenCalledOnce();
  expect(onHide).toHaveBeenCalledOnce();

  rerender(<TableColumnControls label="Currency" columnId="currency" sorts={sorts} collapsed
    onToggleVisibility={onShow}>Currency</TableColumnControls>);
  fireEvent.click(screen.getByRole("button", { name: "Show column Currency" }));
  expect(onShow).toHaveBeenCalledOnce();
});

test("edits several filters and removes each applied filter independently", () => {
  const onApply = vi.fn();
  const columns = [{ field: "currency", label: "Currency" }, { field: "amount", label: "Amount" }];
  const filters = [{ field: "currency", value: '"EUR"' }];
  const { rerender } = render(<TableFilters columns={columns} filters={filters} onApply={onApply} />);
  fireEvent.click(screen.getByText("Filters"));
  const editor = screen.getByRole("form", { name: "Edit filters" });
  fireEvent.input(within(editor).getByLabelText("Amount"), { target: { value: "0" } });
  fireEvent.click(within(editor).getByRole("button", { name: "Apply filters" }));
  expect(onApply).toHaveBeenLastCalledWith([...filters, { field: "amount", value: "0" }]);

  rerender(<TableFilters columns={columns} filters={[...filters, { field: "amount", value: "0" }]}
    onApply={onApply} />);
  const applied = screen.getByRole("list", { name: "Applied filters" });
  expect(applied.textContent).toContain('Currency = "EUR"');
  expect(applied.textContent).toContain("Amount = 0");
  fireEvent.click(within(applied).getByRole("button", { name: "Clear filter Currency" }));
  expect(onApply).toHaveBeenLastCalledWith([{ field: "amount", value: "0" }]);
});
