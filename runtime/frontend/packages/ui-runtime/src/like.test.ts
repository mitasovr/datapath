import { expect, test } from "vitest";
import cases from "../../../../contracts/fixtures/like-cases.json";
import { sqliteLike } from "./like.js";

test.each(cases)("LIKE $pattern matches SQLite semantics", ({ pattern, value, matches }) => {
  expect(sqliteLike(value, pattern)).toBe(matches);
});
