import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

const bundle = readFileSync(new URL("../../../../../examples/basic/hacker_news/ui/bundle.js", import.meta.url), "utf8");
const article = {id: "11", title: "Article", url: "https://example.org/a?q=1#notes", created_at: new Date(2020, 0, 2, 23, 58).toISOString()};
const ask = {id: "12", title: "Ask HN", created_at: "2019-01-01T00:00:00Z"};
const bad = {id: "13", title: "Bad URL", url: "javascript:void(0)", created_at: "2018-01-01T00:00:00Z"};

test("built Hacker News UI uses English controls and errors", () => {
  expect(bundle).not.toMatch(/[\u0400-\u04ff]|\\u04[0-9a-f]{2}/i);
});

test("unavailable feed explains where to check the connection without claiming its state", async () => {
  const page = new Window({url: "https://local.test/hacker-news"});
  const requests: string[] = [];
  page.fetch = vi.fn(async url => {
    requests.push(String(url));
    return page.Response.json({errors:[{message:"internal error"}]});
  });
  try {
    Object.defineProperty(page, "resourcePath", {value:"/"});
    page.eval(bundle);
    await vi.waitFor(() => expect(page.document.body.textContent).toContain("Connect algolia"));
    expect(page.document.body.textContent).not.toContain("internal error");
    expect(requests).toEqual(["/graphql"]);
  } finally {
    await page.happyDOM.close();
  }
});

test("live queries keep arrival order across refreshes and recover without a write", async () => {
  const page = new Window({url: "https://local.test/hacker-news"});
  const replies = [[ask, article], [article, bad], null, [bad, article], [article, ask, bad], []];
  let resume!: () => void;
  const gate = new Promise<void>(resolve => { resume = resolve; });
  const requests: string[] = [];
  page.fetch = vi.fn(async (url, init) => {
    requests.push(String(url));
    const {query} = JSON.parse(String(init?.body));
    expect(query).toContain("hacker_news__hackernews__front_page");
    if (requests.length === 2) await gate;
    const rows = replies.shift();
    return page.Response.json(rows ? {data: {hacker_news__hackernews__front_page: rows.map(row => ({...row, is_read:0}))}} : {errors:[{message:"Offline"}]});
  });
  const body = page.document.body;
  const refresh = () => body.querySelector("button.sync")!.dispatchEvent(new page.MouseEvent("click", {bubbles:true}));
  const links = () => Array.from(body.querySelectorAll("tbody a"), a => [a.textContent, a.getAttribute("href")]);
  try {
    Object.defineProperty(page, "resourcePath", {value:"/"});
    page.eval(bundle);
    await vi.waitFor(() => expect(body.textContent).toContain("Article"));
    expect(links()).toEqual([["Article",article.url],["Ask HN","https://news.ycombinator.com/item?id=12"]]);
    expect(body.textContent).not.toContain("NEW");
    expect(body.textContent).not.toContain("Airbyte");
    expect(body.textContent).toContain("Stories by day");
    expect(body.querySelector("tbody tr td:nth-child(4)")?.textContent).toBe("2 Jan 2020 · 23:58");
    expect(body.querySelector("tbody tr td:last-child")?.textContent).not.toBe("—");
    refresh();
    await vi.waitFor(() => expect(body.querySelectorAll("tbody button")).toHaveLength(0));
    resume();
    await vi.waitFor(() => expect(body.textContent).toContain("NEW"));
    expect(links()[0]).toEqual(["Bad URL","https://news.ycombinator.com/item?id=13"]);
    refresh();
    await vi.waitFor(() => expect(body.textContent).toContain("Offline"));
    expect(body.textContent).toContain("NEW");
    refresh();
    await vi.waitFor(() => expect(body.textContent).not.toContain("NEW"));
    expect(links()[0][0]).toBe("Bad URL");
    refresh();
    await vi.waitFor(() => expect(body.querySelector(".newStory a")?.textContent).toBe("Ask HN"));
    refresh();
    await vi.waitFor(() => expect(body.querySelector("tbody")).toBeNull());
    expect(requests).toEqual(Array(6).fill("/graphql"));
  } finally {
    await page.happyDOM.close();
  }
});

test("read and undo append events and render the authoritative journal, including after reload", async () => {
  const events: unknown[] = [];
  let fail = true;
  let loseReply = false;
  let unread = true;
  let offline = false;
  const open = async () => {
    const page = new Window({url: "https://local.test/hacker-news"});
    page.fetch = vi.fn(async (url, init) => {
      const body = JSON.parse(String(init?.body));
      if (url === "/api/forms") {
        events.push(body);
        if (fail) return new page.Response(null, {status: 400});
        unread = !body.is_read;
        if (loseReply) throw Error("Reply lost");
        return page.Response.json(body, {status: 201});
      }
      expect(url).toBe("/graphql");
      expect(body.query).toContain("is_read");
      if (offline) return page.Response.json({errors:[{message:"Offline"}]});
      return page.Response.json({data:{hacker_news__hackernews__front_page:[
        {...article, is_read:unread ? 0 : 1}, {...ask, is_read:0},
      ]}});
    });
    Object.defineProperty(page, "resourcePath", {value:"/"});
    page.eval(bundle);
    const body = page.document.body;
    const mark = () => body.querySelector("tbody button")!;
    const click = (node = mark()) => node.dispatchEvent(new page.MouseEvent("click", {bubbles:true}));
    await vi.waitFor(() => expect(mark()).toBeTruthy());
    return {page, body, mark, click};
  };
  const first = await open();
  try {
    expect(first.mark().getAttribute("aria-label")).toBe("Mark as read: Article");
    first.click();
    first.click();
    await vi.waitFor(() => expect(first.body.querySelector("[role=alert]")).toBeTruthy());
    expect(events).toEqual([{type:"story_read_event",id:"11",is_read:1}]);
    expect(first.mark().getAttribute("aria-label")).toBe("Mark as read: Article");
    fail = false;
    offline = true;
    first.click();
    await vi.waitFor(() => expect(first.body.textContent).toContain("Offline"));
    expect(first.mark().getAttribute("aria-label")).toBe("Mark as read: Article");
    offline = false;
    first.click(first.body.querySelector(".sync")!);
    await vi.waitFor(() => expect(first.mark().getAttribute("aria-label")).toBe("Mark as unread: Article"));
    expect(first.body.querySelectorAll("tbody .readStory")).toHaveLength(1);
    expect(events).toHaveLength(2);
  } finally { await first.page.happyDOM.close(); }
  const again = await open();
  try {
    expect(again.mark().getAttribute("aria-label")).toBe("Mark as unread: Article");
    again.click();
    await vi.waitFor(() => expect(again.mark().getAttribute("aria-label")).toBe("Mark as read: Article"));
    expect(events[2]).toEqual({type:"story_read_event",id:"11",is_read:0});
    loseReply = true;
    again.click();
    await vi.waitFor(() => expect(again.body.textContent).toContain("Reply lost"));
    again.click();
    expect(events).toHaveLength(4);
    again.click(again.body.querySelector(".sync")!);
    await vi.waitFor(() => expect(again.mark().getAttribute("aria-label")).toBe("Mark as unread: Article"));
    expect(events).toHaveLength(4);
  } finally { await again.page.happyDOM.close(); }
});

test("rapid marks on different stories survive both pending writes and a pending re-read", async () => {
  const page = new Window({url: "https://local.test/hacker-news"});
  const events: string[] = [];
  let reads = 0;
  let finishWrite!: () => void;
  let finishRead!: () => void;
  const firstWrite = new Promise<void>(resolve => { finishWrite = resolve; });
  const firstRefresh = new Promise<void>(resolve => { finishRead = resolve; });
  page.fetch = vi.fn(async (url, init) => {
    if (url === "/api/forms") {
      const row = JSON.parse(String(init?.body));
      events.push(row.id);
      if (row.id === "11") await firstWrite;
      return page.Response.json(row, {status:201});
    }
    const rows = [article, ask, bad].map(row => ({...row, is_read: Number(events.includes(row.id))}));
    if (++reads === 2) await firstRefresh;
    return page.Response.json({data:{hacker_news__hackernews__front_page:rows}});
  });
  const body = page.document.body;
  const click = (index: number) => body.querySelectorAll("tbody button")[index]
    .dispatchEvent(new page.MouseEvent("click", {bubbles:true}));
  try {
    Object.defineProperty(page, "resourcePath", {value:"/"});
    page.eval(bundle);
    await vi.waitFor(() => expect(body.querySelectorAll("tbody button")).toHaveLength(3));
    click(0);
    click(1);
    click(1);
    expect(events).toEqual(["11"]);
    finishWrite();
    await vi.waitFor(() => expect(reads).toBe(2));
    click(2);
    finishRead();
    await vi.waitFor(() => expect(body.querySelectorAll(".readStory")).toHaveLength(3));
    expect(events).toEqual(["11","12","13"]);
    expect(reads).toBe(3);
  } finally {
    finishWrite();
    finishRead();
    await page.happyDOM.close();
  }
});
