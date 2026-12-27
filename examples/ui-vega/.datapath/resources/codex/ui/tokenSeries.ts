type Sample = {at?:string, total_tokens?:number};
type Activity = {at?:string, kind:string, text:string};
type Group<T> = {time:number, x:number, total:number, rows:T[]};

function hasTokens(sample: Sample): sample is Sample & {total_tokens: number} {
  const tokens = sample.total_tokens;
  return typeof tokens === "number" && Number.isFinite(tokens) && tokens >= 0;
}

function timed<T extends {at?:string}>(rows:T[]) {
  return rows.map(row=>({row,time:Date.parse(row.at || "")}))
    .filter(p=>Number.isFinite(p.time)).sort((a,b)=>a.time-b.time);
}

// Position events by wall time. A token sample reports a response, not the
// cost of an individual event. Only the SVG path is reduced for long sessions.
export function tokenSeries<T extends Activity>(samples:Sample[], items:T[], kind="") {
  const events = timed(items);
  const usage = timed(samples.filter(hasTokens));
  const start = Math.min(events[0]?.time ?? Infinity,usage[0]?.time ?? Infinity);
  const end = Math.max(events.at(-1)?.time ?? -Infinity,usage.at(-1)?.time ?? -Infinity);
  const position = (time:number)=>end===start ? 0.5 : (time-start)/(end-start);
  const total = usage.reduce((n,p)=>n+p.row.total_tokens,0);
  const height = (value:number)=>Math.round(160*(1-value/(total || 1)));
  const groups:Group<T>[] = [];
  let consumed = 0, cursor = 0;
  let sample = usage[cursor];
  for (const {row,time} of events) {
    if (kind && row.kind!==kind) continue;
    while (sample && sample.time <= time) {
      consumed += sample.row.total_tokens;
      sample = usage[++cursor];
    }
    const x = position(time);
    const previous = groups.at(-1);
    if (previous && x-previous.x<0.115) previous.rows.push(row);
    else groups.push({time,x,total:consumed,rows:[row]});
  }
  // Aggregate into one step per horizontal coordinate. Preserve the final sum.
  const bins = new Map<number,number>();
  for (const {row,time} of usage) {
    const x = Math.round(position(time)*800);
    bins.set(x,(bins.get(x)||0)+row.total_tokens);
  }
  let path="M0 160", running=0;
  for (const [x,delta] of bins) {
    running+=delta;
    path+="H"+x+"V"+height(running);
  }
  path+="H800";
  return {start,end,total,path,groups,hasUsage:usage.length>0,undated:items.length-events.length,
    missing:samples.length-usage.length};
}
