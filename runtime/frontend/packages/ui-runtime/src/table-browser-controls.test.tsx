// @vitest-environment happy-dom
import React from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { cycleTableSort, TableColumnControls, TableFilters } from "./table-browser-controls.js";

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
  const { rerender } = render(<TableColumnControls label="Валюта" columnId="currency" sorts={sorts}
    onSort={onSort} onToggleVisibility={onHide}>Валюта</TableColumnControls>);
  const sort = screen.getByRole("button", { name: /Валюта.*по возрастанию.*2/ });
  expect(sort.textContent).toContain("↑");
  fireEvent.click(sort);
  fireEvent.click(screen.getByRole("button", { name: "Скрыть колонку Валюта" }));
  expect(onSort).toHaveBeenCalledOnce();
  expect(onHide).toHaveBeenCalledOnce();

  rerender(<TableColumnControls label="Валюта" columnId="currency" sorts={sorts} collapsed
    onToggleVisibility={onShow}>Валюта</TableColumnControls>);
  fireEvent.click(screen.getByRole("button", { name: "Показать колонку Валюта" }));
  expect(onShow).toHaveBeenCalledOnce();
});

test("edits several filters and removes each applied filter independently", () => {
  const onApply = vi.fn();
  const columns = [{ field: "currency", label: "Валюта" }, { field: "amount", label: "Сумма" }];
  const filters = [{ field: "currency", value: '"EUR"' }];
  const { rerender } = render(<TableFilters columns={columns} filters={filters} onApply={onApply} />);
  fireEvent.click(screen.getByText("Фильтры"));
  const editor = screen.getByRole("form", { name: "Настроить фильтры" });
  fireEvent.change(within(editor).getByLabelText("Сумма"), { target: { value: "0" } });
  fireEvent.click(within(editor).getByRole("button", { name: "Применить фильтры" }));
  expect(onApply).toHaveBeenLastCalledWith([...filters, { field: "amount", value: "0" }]);

  rerender(<TableFilters columns={columns} filters={[...filters, { field: "amount", value: "0" }]}
    onApply={onApply} />);
  const applied = screen.getByRole("list", { name: "Применённые фильтры" });
  expect(applied.textContent).toContain('Валюта = "EUR"');
  expect(applied.textContent).toContain("Сумма = 0");
  fireEvent.click(within(applied).getByRole("button", { name: "Снять фильтр Валюта" }));
  expect(onApply).toHaveBeenLastCalledWith([{ field: "amount", value: "0" }]);
});
