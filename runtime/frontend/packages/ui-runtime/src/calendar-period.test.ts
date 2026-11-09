import { expect, test } from "vitest";
import { calendarPeriod } from "./calendar-period.js";

test("current week starts Monday and can cross a year boundary", () => {
  expect(calendarPeriod("week", new Date(2026, 0, 1, 12))).toEqual({
    start: "2025-12-29", end: "2026-01-05",
  });
  expect(calendarPeriod("week", new Date(2026, 10, 8, 12))).toEqual({
    start: "2026-11-02", end: "2026-11-09",
  });
});

test("month and quarter use exclusive ends at the next calendar boundary", () => {
  const now = new Date(2026, 11, 31, 12);
  expect(calendarPeriod("month", now)).toEqual({ start: "2026-12-01", end: "2027-01-01" });
  expect(calendarPeriod("quarter", now)).toEqual({ start: "2026-10-01", end: "2027-01-01" });
  expect(calendarPeriod("all", now)).toBeUndefined();
});
