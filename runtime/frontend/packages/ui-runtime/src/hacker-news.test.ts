import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

const bundle = readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/dashboard/ui/bundle.js", import.meta.url), "utf8");
const article = {id: "11", title: "Article", url: "https://example.org/a?q=1#notes", created_at: new Date(2020, 0, 2, 23, 58).toISOString()};
const ask = {id: "12", title: "Ask HN", created_at: "2019-01-01T00:00:00Z"};
const bad = {id: "13", title: "Bad URL", url: "javascript:void(0)", created_at: "2018-01-01T00:00:00Z"};

test("live queries keep arrival order across refreshes and recover without a write", async () => {
  const page = new Window({url: "https://local.test/hacker-news"});
  const replies = [[ask, article], [article, bad], null, [bad, article], [article, ask, bad], []];
  const requests: string[] = [];
  page.fetch = vi.fn(async (url, init) => {
    requests.push(String(url));
    const {query} = JSON.parse(String(init?.body));
    expect(query).toContain("dashboard__hackernews__front_page");
    const rows = replies.shift();
    return page.Response.json(rows ? {data: {dashboard__hackernews__front_page: rows}} : {errors:[{message:"Offline"}]});
  });
  const body = page.document.body;
  const refresh = () => body.querySelector("button.sync")!.dispatchEvent(new page.MouseEvent("click", {bubbles:true}));
  const links = () => Array.from(body.querySelectorAll("tbody a"), a => [a.textContent, a.getAttribute("href")]);
  try {
    page.eval(bundle);
    await vi.waitFor(() => expect(body.textContent).toContain("Article"));
    expect(links()).toEqual([["Article",article.url],["Ask HN","https://news.ycombinator.com/item?id=12"]]);
    expect(body.textContent).not.toContain("NEW");
    expect(body.textContent).not.toContain("Airbyte");
    expect(body.textContent).toContain("Stories by day");
    expect(body.querySelector("tbody tr td:nth-child(4)")?.textContent).toBe("2 Jan 2020 · 23:58");
    expect(body.querySelector("tbody tr td:last-child")?.textContent).not.toBe("—");
    refresh();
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
