export const day = 86400000;
type Point = {t: number, used: number, reset?: number};

// A missing observation is not a reset. Only a measured decline starts a new cycle.
export function week(points: Point[]) {
  let first: Point | undefined;
  let previous: Point | undefined;
  for (const point of points) {
    if (previous && point.used < previous.used) {
      // Concurrent sessions can report a one-point correction with the same reset.
      const sameReset = previous.reset && point.reset && Math.abs(previous.reset - point.reset) <= 60;
      if (!sameReset || previous.used - point.used > 1 || point.used === 0) first = undefined;
    }
    if (!first && point.used > 0) first = point;
    previous = point;
  }
  const last = previous;
  if (!first || !last) return {start:null, end:null, forecast:null};
  const start = first.t;
  const end = start + 7 * day;
  let forecast: Point | null = null;
  if (last.t > start && last.t < end) {
    const rate = (last.used - first.used) / (last.t - start);
    const cap = rate > 0 ? last.t + (100 - last.used) / rate : Infinity;
    forecast = cap <= end ? {t:cap, used:100} : {t:end, used:last.used + rate * (end - last.t)};
  }
  return {start, end, forecast};
}

// Bound SVG mutations without sampling the data used to estimate the week.
export function chartPoints(points: Point[], start: number) {
  if (points.length <= 80) return points;
  const keep = new Set([0, points.length - 1]);
  const first = points.findIndex(p => p.t === start);
  if (first >= 0) keep.add(first);
  const width = Math.ceil(points.length / 36);
  let previous: Point | undefined;
  let reset = -1;
  let low: [number, Point] | undefined;
  let high: [number, Point] | undefined;
  for (const entry of points.entries()) {
    const [i, point] = entry;
    if (i <= first && previous && point.used < previous.used) reset = i;
    previous = point;

    // Keep the first minimum and the last maximum of each bucket.
    if (!low || point.used < low[1].used) low = entry;
    if (!high || point.used >= high[1].used) high = entry;
    if ((i + 1) % width === 0 || i === points.length - 1) {
      keep.add(low[0]);
      keep.add(high[0]);
      low = high = undefined;
    }
  }
  if (reset > 0) {
    keep.add(reset - 1);
    keep.add(reset);
  }
  return points.filter((_, i) => keep.has(i));
}
