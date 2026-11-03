import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";

const styles = readFileSync(new URL("./styles.css", import.meta.url), "utf8");

describe("task tracker page scrolling", () => {
  test("keeps the tracker headers sticky without an internal vertical scroller", () => {
    expect(styles).toMatch(/\.dp-tracker-header-row\s*{[^}]*position:\s*sticky;[^}]*top:\s*0;/s);
    expect(styles).not.toMatch(/\.dp-tracker-vertical-scroll/);
    expect(styles).toMatch(/\.dp-task-tracker\s*{[^}]*overflow:\s*clip;/s);
    expect(styles).toMatch(/\.dp-card:has\(\.dp-task-tracker\)\s*{[^}]*overflow:\s*visible;/s);
  });
});
