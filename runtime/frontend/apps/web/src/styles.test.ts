import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";

const styles = readFileSync(new URL("./styles.css", import.meta.url), "utf8");

describe("resource style boundaries", () => {
  test("does not ship retired widget styles", () => {
    expect(styles).not.toMatch(/\.dp-(task-tracker|todo|tracker-)/);
  });
});
