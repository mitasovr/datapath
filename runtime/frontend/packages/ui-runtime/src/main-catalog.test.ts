import { readFileSync } from "node:fs";
import { Window } from "happy-dom";
import { expect, test, vi } from "vitest";

const root = new URL("../../../../../", import.meta.url);
const bundle = (path: string) => readFileSync(new URL(path + "/ui/bundle.js", root), "utf8");

test("the built main catalog links to the table browser, which displays only granted sources", async () => {
  const page = new Window({url: "https://local.test/main"});
  const destination = new Window({url: "https://local.test/tables"});
  try {
    page.eval(bundle("examples/basic/main"));
    await vi.waitFor(() => expect(page.document.querySelector('a[href="/tables"]')).toBeTruthy());
    const link = page.document.querySelector<HTMLAnchorElement>('a[href="/tables"]')!;
    expect(link.textContent).toContain("Table Browser");
    let target: string | undefined;
    link.addEventListener("click", event => {
      // The gateway acceptance test follows this URL and loads its actual modules.
      event.preventDefault();
      target = link.href;
    });
    link.click();
    expect(target).toBe(destination.location.href);
    const request = vi.fn();
    destination.fetch = request;
    Object.defineProperty(destination, "workerQueryFields", {
      value: ["north_store__stock__browse_table", "other__db__secret"],
    });
    Object.defineProperty(destination, "resourcePath", {value:"/"});
    destination.eval(bundle("examples/basic/table_browser"));
    await vi.waitFor(() => expect(destination.document.body.textContent).toContain("Table catalog"));
    const buttons = Array.from(destination.document.querySelectorAll("button"), item => item.textContent);
    expect(buttons).toEqual([expect.stringContaining("North Store")]);
    expect(request).not.toHaveBeenCalled();
  } finally {
    await page.happyDOM.close();
    await destination.happyDOM.close();
  }
});
