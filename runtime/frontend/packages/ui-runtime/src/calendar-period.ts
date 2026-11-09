interface CalendarRange {
  start: string;
  end: string;
}

function localDay(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function calendarPeriod(period: unknown, now = new Date()): CalendarRange | undefined {
  const year = now.getFullYear();
  const month = now.getMonth();
  if (period === "week") {
    const monday = now.getDate() - ((now.getDay() + 6) % 7);
    return { start: localDay(new Date(year, month, monday)), end: localDay(new Date(year, month, monday + 7)) };
  }
  if (period === "month" || period === "quarter") {
    const startMonth = period === "month" ? month : month - month % 3;
    const duration = period === "month" ? 1 : 3;
    return { start: localDay(new Date(year, startMonth, 1)), end: localDay(new Date(year, startMonth + duration, 1)) };
  }
  return undefined;
}

export function containsCalendarDay(range: CalendarRange, day: unknown): boolean {
  return typeof day === "string" && day >= range.start && day < range.end;
}
