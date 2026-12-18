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
  const last = points[points.length - 1];
  if (!first) return {start:null, end:null, forecast:null};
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
  for (let i = first; i > 0; i--) {
    if (points[i].used < points[i-1].used) {
      keep.add(i-1);
      keep.add(i);
      break;
    }
  }
  const width = Math.ceil(points.length / 36);
  for (let i = 0; i < points.length; i += width) {
    let low = i, high = i;
    for (let j = i + 1; j < Math.min(points.length, i + width); j++) {
      if (points[j].used < points[low].used) low = j;
      if (points[j].used >= points[high].used) high = j;
    }
    keep.add(low);
    keep.add(high);
  }
  return points.filter((_, i) => keep.has(i));
}
