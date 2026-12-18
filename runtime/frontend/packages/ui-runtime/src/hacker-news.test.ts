import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

test("story titles link directly to the article or Hacker News discussion", async () => {
  const page = new Window({url: "https://local.test/hacker-news"});
  const today = new Date();
  today.setHours(0, 7, 0, 0);
  const loaded_at = today.toISOString();
  const stories = [
    {objectID: "11", title: "Article", url: "https://example.org/a?q=1#notes", is_new: true, loaded_at, created_at: new Date(2020, 0, 2, 23, 58).toISOString()},
    {objectID: "12", title: "Ask HN"},
    {objectID: "13", title: "Bad URL", url: "javascript:void(0)"},
  ];
  page.fetch = vi.fn(async () => page.Response.json({data: {
    dashboard__hackernews__front_page: [{refreshed_at: loaded_at, stories: JSON.stringify(stories)}],
    dashboard__hackernews__hackernews_news_by_day: [],
    dashboard__hackernews__hackernews_top: [],
  }}));
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/dashboard/ui/bundle.js", import.meta.url), "utf8"));
    const body = page.document.body;
    await vi.waitFor(() => expect(body.textContent).toContain("Article"));
    expect(Array.from(body.querySelectorAll("tbody a"), a => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Article", stories[0].url],
      ["Ask HN", "https://news.ycombinator.com/item?id=12"],
      ["Bad URL", "https://news.ycombinator.com/item?id=13"],
    ]);
    expect(body.querySelector("tbody button, tbody code")).toBeNull();
    expect(body.textContent).not.toContain("example.org");
    expect(body.textContent).toContain("NEW");
    expect(body.textContent).not.toContain("UTC");
    expect(body.querySelector(".feedHead p")?.textContent).toContain("00:07");
    expect(body.querySelector("thead th:last-child")?.textContent).toBe("Loaded ↓");
    expect(body.querySelector("tbody tr td:last-child")?.textContent).toBe("00:07");
    expect(body.querySelector("tbody tr td:nth-child(4)")?.textContent).toBe("2 Jan 2020 · 23:58");
    expect(body.querySelector("tbody tr:last-child td:last-child")?.textContent).toBe("—");
  } finally {
    await page.happyDOM.close();
  }
});
