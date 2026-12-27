import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

test("Codex keeps the latest sessions after a failed manual sync and retries", async () => {
  const page = new Window({url: "https://local.test/codex"});
  Object.defineProperty(page, "Intl", {value: undefined});
  let requests = 0;
  page.fetch = vi.fn(async (url, init) => {
    if (url === "/api/forms") {
      expect(JSON.parse(String(init?.body))).toEqual({ type: "codex_refresh", feed: "sync" });
      return page.Response.json({uuid:String(++requests)});
    }
    const items = [1,2].map(n => ({name:"Thread "+n,id:String(n),updated_at:n,created_at:1}));
    return page.Response.json({data:{codex__history__limits:[{
      request_id:String(requests),status:"success",items:JSON.stringify([45,0,6,26].map((used_percent,i)=>({
        at:new Date(i*86400000).toISOString(), rows:[{bucket:"codex",window:"primary",duration_minutes:10080,resets_at:345600,used_percent}]
      }))),
    }],codex__history__sessions:[{
      request_id:String(requests),status:requests===1?"failed":"success",items:JSON.stringify(items),
    }]}});
  });
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/codex/ui/bundle.js", import.meta.url), "utf8"));
    const body = page.document.body;
    await vi.waitFor(() => expect(body.querySelector("article button")?.textContent).toBe("Thread 2"));
    expect(requests).toBe(0);
    expect(body.querySelector("header button")?.textContent).toBe("Refresh");
    expect(body.textContent).not.toMatch(/\p{Script=Cyrillic}/u);
    expect(body.textContent).toContain("Estimated start");
    expect(body.textContent).not.toContain("Refresh limits");
    expect(body.textContent).toContain("74% remaining");
    expect(body.textContent).toContain("Usage before reset · 45%");
    expect(body.querySelectorAll("svg circle")).toHaveLength(3);
    expect(body.textContent).toContain("Without a reset · 100%");
    body.querySelector("header button")!.click();
    await vi.waitFor(() => expect(body.querySelector("[role=alert]")).toBeTruthy());
    expect(body.textContent).toContain("Thread 1");
    body.querySelector("header button")!.click();
    await vi.waitFor(() => expect(requests).toBe(2));
    await vi.waitFor(() => expect(body.querySelector("[role=alert]")).toBeNull());
  } finally { await page.happyDOM.close(); }
});

test("weekly forecast requires two distinct observations inside the active week", async () => {
  const {day, week} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/week");
  const first = {t: 0, used: 10};
  const noPace = {start: 0, end: 7 * day, forecast: null};
  expect(week([])).toEqual({start: null, end: null, forecast: null});
  expect(week([first])).toEqual(noPace);
  expect(week([first, {t: 0, used: 20}])).toEqual(noPace);
  expect(week([first, {t: 7 * day, used: 30}])).toEqual(noPace);
});

test("chart reduction keeps the first low and last high through the final partial bucket", async () => {
  const {chartPoints} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/week");
  const points = Array.from({length: 82}, (_, t) => ({t, used: 15}));
  expect(chartPoints([], -1)).toEqual([]);
  expect(chartPoints(points.slice(0, 80), -1)).toEqual(points.slice(0, 80));
  for (const length of [81, 82]) {
    const samples = points.slice(0, length);
    expect(chartPoints(samples, -1)).toEqual(samples.filter(({t}) => t % 3 !== 1));
  }
});

test("token markers consume simultaneous samples once and stop at the end of the series", async () => {
  const {tokenSeries} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/tokenSeries");
  const at = (t: number) => new Date(t * 1000).toISOString();
  const events = [0, 1, 2].map(t => ({at: at(t), kind: "file", text: String(t)}));
  const usage = [0, 3, 5, -1, NaN].map(total_tokens => ({at: at(1), total_tokens}));
  const result = tokenSeries([...usage, {at: at(1)}], events);
  expect(result.groups.map(group => group.total)).toEqual([0, 8, 8]);
  expect(result).toMatchObject({total: 8, missing: 3, hasUsage: true});
  expect(tokenSeries([{at: at(1), total_tokens: 0}], events.slice(1, 2))).toMatchObject({
    hasUsage: true, total: 0, groups: [{x: 0.5, total: 0}],
  });
});

test("weekly pace follows observed declines and irregular timestamps", async () => {
  const {week} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/week");
  const day = 86400000;
  const point = (t:number, used:number) => ({t:t*day,used});
  const old = point(0,90);
  const a = point(1,10);
  expect(week([old,a]).forecast).toBeNull();
  const data = week([old,a,point(1.5,20),point(3,30)]);
  expect(data.start).toBe(day);
  expect(data.end).toBe(8*day);
  expect(data.forecast).toEqual(point(8,80));
  expect(week([old,point(1,0)]).start).toBeNull();
  expect(week([old,point(1,0),point(2,20),point(3,60)]).forecast).toEqual(point(4,100));
  expect(week([a,point(2,10)]).forecast).toEqual(point(8,10));
});

test("dense usage retains reset and endpoints within the worker budget", async () => {
  const {chartPoints} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/week");
  const samples = Array.from({length:3000}, (_,t) => ({t,used:t<401?80:Math.floor((t-401)/100)}));
  const visible = chartPoints(samples,501);
  expect(visible.length).toBeLessThanOrEqual(80);
  for (const i of [0,400,401,501,2999]) expect(visible).toContainEqual(samples[i]);
});

test("one percent jitter with the same reset stays in the week", async () => {
  const {week} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/week");
  const samples = [1,2,1,2].map((used,t)=>({used,t,reset:123456+t}));
  expect(week(samples).start).toBe(0);
  expect(week([...samples,{used:1,t:4,reset:555555}]).start).toBe(4);
});

test("session route loads a single detail, switches tabs and returns to list", async () => {
  const page = new Window({url:"https://local.test/codex"});
  const id = "01234567-abcd-1234-5678-000000000001";
  let posts = 0;
  page.fetch = vi.fn(async (url, init) => {
    const body = JSON.parse(String(init?.body));
    if (url === "/api/forms") {
      posts++;
      return page.Response.json({uuid:"req"});
    }
    const data = [
      {stream:"threads",data:{thread_id:id,model:"Example"}},
      {stream:"turns",data:{thread_id:id,turn_id:"a",status:"completed"}},
      {stream:"items",data:{thread_id:id,turn_id:"a",kind:"user",text:"A question"}},
      {stream:"items",data:{thread_id:id,turn_id:"a",kind:"file",text:"demo.py",action:"update"}},
    ];
    return page.Response.json({data:{
      codex__history__sessions:[{status:"success",items:JSON.stringify([{id,name:"Example session",archived:0,worktrees:[
        {path:"/tmp/Example #1",name:"Main",branch:"feature/demo",commands:3,repo:"Example",dirty:true,unpushed:2},
        {path:"/tmp/worktrees/abcd/demo",name:"abcd",commands:0,repo:"demo",dirty:false,comparison:"no_remote"},
      ]}])}],
      codex__history__limits:[],
      codex__history__detail:[{thread_id:id,request_id:"req",status:"success",items:JSON.stringify(data)}],
    }});
  });
  const body = page.document.body;
  const button = (label:string) => Array.from(body.querySelectorAll("button")).find(b=>b.textContent?.startsWith(label))!;
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/codex/ui/bundle.js", import.meta.url), "utf8"));
    await vi.waitFor(()=>expect(button("Example session")).toBeTruthy());
    expect(body.querySelector("article a")?.getAttribute("href")).toBe("vscode://file/tmp/Example%20%231/");
    expect(body.textContent).toContain("+1");
    expect(body.textContent).toContain("Changes");
    expect(body.textContent).toContain("2 unpushed");
    button("Example session").click();
    await vi.waitFor(()=>expect(body.textContent).toContain("A question"));
    expect(page.location.search).toContain(id);
    expect(body.textContent).toContain("feature/demo");
    expect(body.textContent).toContain("3 commands");
    expect(body.textContent).toContain("Clean");
    expect(body.textContent).toContain("No remote refs");
    expect(body.textContent).toContain("/tmp/worktrees/abcd/demo");
    button("Files").click();
    await vi.waitFor(()=>expect(body.textContent).toContain("demo.py"));
    button("← Sessions").click();
    await vi.waitFor(()=>expect(page.location.search).toBe(""));
    expect(posts).toBe(0);
  } finally {await page.happyDOM.close();}
});

test("missing local history never submits a job", async () => {
  const page = new Window({url:"https://local.test/codex"});
  const id = "01234567-abcd-1234-5678-000000000001";
  let posts = 0, checks = 0;
  page.fetch = vi.fn(async (url, init) => {
    if (url === "/api/forms") {
      posts++;
      return page.Response.json({uuid:"req"});
    }
    const body = JSON.parse(String(init?.body));
    if (body.variables?.id === id) checks++;
    return page.Response.json({data:{
      codex__history__sessions:[{status:"success",items:JSON.stringify([{id,name:"Session A"}])}],
      codex__history__limits:[],
      codex__history__detail:[],
    }});
  });
  const body = page.document.body;
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/codex/ui/bundle.js", import.meta.url), "utf8"));
    await vi.waitFor(()=>expect(body.querySelector("article button")).toBeTruthy());
    body.querySelector("article button")!.click();
    await vi.waitFor(()=>expect(body.textContent).toContain("No local history"));
    expect(checks).toBe(1);
    expect(posts).toBe(0);
  } finally {await page.happyDOM.close();}
});

test("token timeline sorts usage, groups close events and preserves exact totals", async () => {
  const {tokenSeries} = await import("../../../../../examples/ui-vega/.datapath/resources/codex/ui/tokenSeries");
  const at = (i:number) => new Date(i*1000).toISOString();
  const events = [100,0,1,1].map((i,n)=>({at:at(i),kind:"file",text:String(n)}));
  const result = tokenSeries([{at:at(60),total_tokens:12},{at:at(1),total_tokens:3}],events);
  expect(result.total).toBe(15);
  expect(result.groups.map(g=>g.rows.length)).toEqual([3,1]);
  expect(result.groups[0].rows.map(e=>e.text)).toEqual(["1","2","3"]);
  expect(result.groups[1].total).toBe(15);
  const sparse = tokenSeries([],events);
  expect(sparse.hasUsage).toBe(false);
  expect(sparse.groups).toHaveLength(2);
  const dense = tokenSeries(Array.from({length:5000},(_,i)=>({at:at(i),total_tokens:1})),
    Array.from({length:5000},(_,i)=>({at:at(i),kind:"command",text:"cat"})));
  expect(dense.total).toBe(5000);
  expect(dense.path.length).toBeLessThan(16000);
  expect(dense.groups.length).toBeLessThanOrEqual(10);
  expect(dense.groups.flatMap(g=>g.rows)).toHaveLength(5000);
});

test("session chart opens and dismisses a marker and steps through simultaneous events", async () => {
  const id = "01234567-abcd-1234-5678-000000000001";
  const page = new Window({url:"https://local.test/codex?session="+id});
  const at = "2026-01-01T10:12:34Z";
  const items = [
    {stream:"turns",data:{thread_id:id,turn_id:"one",at}},
    {stream:"token_usage",data:{thread_id:id,turn_id:"one",at,total_tokens:1234}},
    {stream:"turns",data:{thread_id:id,turn_id:"two",at}},
    {stream:"turns",data:{thread_id:id,turn_id:"three",at}},
    ...[100,300].map(input_tokens=>({stream:"token_usage",data:{thread_id:id,turn_id:"two",input_tokens,
      cached_input_tokens:100,output_tokens:30,reasoning_output_tokens:10,total_tokens:input_tokens+30}})),
    {stream:"items",data:{thread_id:id,turn_id:"two",kind:"tool",action:"ContextCompaction",text:"Context compacted"}},
    ...Array.from({length:18},(_,i)=>({stream:"items",data:{thread_id:id,turn_id:"three",kind:"command",text:i ? "Run "+(i+1) : "curl",details:"POST localhost:3281/graphql",masked_command:"curl -H [REDACTED] "+"x".repeat(2400)+" | wc -l"}})),
    ...["file","skill"].map(kind=>({stream:"items",data:{thread_id:id,turn_id:"one",kind,at,text:kind+" detail"}})),
  ];
  page.fetch = vi.fn(async () => page.Response.json({data:{
    codex__history__sessions:[{status:"success",items:JSON.stringify([{id,name:"Example"}])}],
    codex__history__limits:[],
    codex__history__detail:[{thread_id:id,status:"success",items:JSON.stringify(items)}],
  }}));
  const body=page.document.body;
  const dialog=()=>body.querySelector('[role="dialog"]');
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/codex/ui/bundle.js", import.meta.url), "utf8"));
    const marker=()=>body.querySelector('g[aria-label="Open 2 events"]');
    await vi.waitFor(()=>expect(marker()).toBeTruthy());
    marker()!.querySelector("circle")!.dispatchEvent(new page.MouseEvent("click",{bubbles:true}));
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("file detail"));
    expect(dialog()?.textContent).toContain("1,234");
    const detail=()=>dialog()?.querySelector("article")?.textContent;
    const nav=(label:string)=>dialog()!.querySelector<HTMLButtonElement>("button[aria-label='"+label+"']")!;
    expect(nav("Event 1: File (selected)").textContent).toContain("file detail");
    expect(nav("Event 1: File (selected)").textContent).toContain("2026");
    expect(nav("Previous event").className).toBeTruthy();
    nav("Event 2: Skill").click();
    await vi.waitFor(()=>expect(detail()).toContain("skill detail"));
    nav("Previous event").click();
    await vi.waitFor(()=>expect(detail()).toContain("file detail"));
    dialog()!.querySelector('button[aria-label="Next event"]')!.click();
    await vi.waitFor(()=>expect(detail()).toContain("skill detail"));
    dialog()!.querySelector('button[aria-label="Close event details"]')!.click();
    await vi.waitFor(()=>expect(dialog()).toBeNull());
    const click=(label:string)=>body.querySelector('[aria-label="'+label+'"]')!.dispatchEvent(new page.MouseEvent("click",{bubbles:true}));
    click("Turn 2 token details");
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("50.0%"));
    for (const text of ["Uncached input200","Output excluding reasoning40","Reasoning20","Total tokens460"])
      expect(dialog()?.textContent).toContain(text);
    click("Close turn details");
    await vi.waitFor(()=>expect(dialog()).toBeNull());
    click("Turn 3 token details");
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("Cache hit rate—"));
    click("Close turn details");
    await vi.waitFor(()=>expect(dialog()).toBeNull());
    click("Turn 3 events");
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("Events 1–7 of 18"));
    expect(dialog()?.textContent).not.toContain("POST localhost");
    nav("Show command details").click();
    await vi.waitFor(()=>expect(detail()).toContain("POST localhost:3281/graphql"));
    expect(detail()).toContain("curl -H [REDACTED]");
    expect(detail()).not.toContain("wc -l");
    Array.from(dialog()!.querySelectorAll("button")).find(b=>b.textContent==="Continue")!.click();
    await vi.waitFor(()=>expect(detail()).toContain("wc -l"));
    nav("Hide command details").click();
    await vi.waitFor(()=>expect(detail()).not.toContain("POST localhost"));
    nav("Show command details").click();
    await vi.waitFor(()=>expect(detail()).toContain("POST localhost"));
    nav("Later events").click();
    await vi.waitFor(()=>expect(dialog()?.textContent).not.toContain("POST localhost"));
    await vi.waitFor(()=>expect(detail()).toContain("Run 8"));
    nav("Previous event").click();
    await vi.waitFor(()=>expect(nav("Event 7: Command (selected)")).toBeTruthy());
    nav("Later events").click();
    await vi.waitFor(()=>expect(detail()).toContain("Run 8"));
    nav("Later events").click();
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("Events 15–18 of 18"));
    nav("Event 18: Command").click();
    await vi.waitFor(()=>expect(nav("Next event").disabled).toBe(true));
    nav("Close event details").click();
    await vi.waitFor(()=>expect(dialog()).toBeNull());
    click("Turn 2 context compaction");
    await vi.waitFor(()=>expect(dialog()?.textContent).toContain("Context compacted"));
    expect(nav("Next event")).toBeNull();
  } finally {await page.happyDOM.close();}
});
