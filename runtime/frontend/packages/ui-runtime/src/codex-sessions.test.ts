import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

test("Codex keeps the latest sessions after a failed manual sync and retries", async () => {
  const page = new Window({url: "https://local.test/codex"});
  Object.defineProperty(page, "Intl", {value: undefined});
  let requests = 0;
  page.fetch = vi.fn(async (url, init) => {
    if (url === "/api/forms") {
      expect(JSON.parse(String(init?.body))).toEqual({ type: "codex_refresh", feed: "sessions" });
      return page.Response.json({uuid:String(++requests)});
    }
    const items = [1,2].map(n => ({name:"Thread "+n,id:String(n),updated_at:n,created_at:1}));
    return page.Response.json({data:{codex__history__sessions:[{
      request_id:String(requests),status:requests===1?"failed":"success",items:JSON.stringify(items),
    }]}});
  });
  try {
    page.eval(readFileSync(new URL("../../../../../examples/ui-vega/.datapath/resources/codex/ui/bundle.js", import.meta.url), "utf8"));
    const body = page.document.body;
    await vi.waitFor(() => expect(body.querySelector("article button")?.textContent).toBe("Thread 2"));
    expect(requests).toBe(0);
    body.querySelector("header button")!.click();
    await vi.waitFor(() => expect(body.querySelector("[role=alert]")).toBeTruthy());
    expect(body.textContent).toContain("Thread 1");
    body.querySelector("header button")!.click();
    await vi.waitFor(() => expect(requests).toBe(2));
    await vi.waitFor(() => expect(body.querySelector("[role=alert]")).toBeNull());
  } finally { await page.happyDOM.close(); }
});
