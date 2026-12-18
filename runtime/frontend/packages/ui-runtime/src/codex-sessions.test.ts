import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

test("Codex keeps the latest sessions after a failed manual sync and retries", async () => {
  const page = new Window({url: "https://local.test/codex"});
  Object.defineProperty(page, "Intl", {value: undefined});
  let requests = 0;
  page.fetch = vi.fn(async (url, init) => {
    if (url === "/api/forms") {
      expect(JSON.parse(String(init?.body))).toEqual({ type: "codex_refresh", feed: "all" });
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
