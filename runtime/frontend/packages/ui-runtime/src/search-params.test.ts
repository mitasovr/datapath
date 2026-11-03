import { describe, expect, test } from "vitest";
import type { SearchParameterDeclarations } from "@datapath/contracts";
import {
  composeSearchParameterDeclarations,
  parseSearchParameters,
  writeSearchParameters,
} from "./search-params.js";

const declarations: SearchParameterDeclarations = {
  interval: { type: "enum", values: ["1h", "24h", "7d"], default: "24h" },
  archived: { type: "boolean", default: false },
  limit: { type: "integer", minimum: 1, maximum: 100, default: 20 },
  score: { type: "number", minimum: 0 },
  query: { type: "string", allowEmpty: false },
  tag: { type: "array", items: { type: "string", allowEmpty: false }, default: [] },
};

describe("page search parameter codecs", () => {
  test("parses typed scalar and repeated array values", () => {
    const parsed = parseSearchParameters(
      declarations,
      new URLSearchParams("interval=7d&archived=true&limit=50&score=1.5&query=roadmap&tag=ui&tag=api"),
    );

    expect(parsed).toEqual({
      values: {
        interval: "7d",
        archived: true,
        limit: 50,
        score: 1.5,
        query: "roadmap",
        tag: ["ui", "api"],
      },
      invalid: [],
    });
  });

  test("uses defaults and reports malformed, duplicate, empty, and out-of-range values", () => {
    const parsed = parseSearchParameters(
      declarations,
      new URLSearchParams("interval=year&archived=1&limit=0&query=&score=2&score=3&tag=ui&tag="),
    );

    expect(parsed.values).toEqual({
      interval: "24h",
      archived: false,
      limit: 20,
      tag: [],
    });
    expect(parsed.invalid).toEqual(["interval", "archived", "limit", "score", "query", "tag"]);
  });

  test.each(["0x10", "1e3", " 1", "1 ", "+", ".", "Infinity", "NaN"])(
    "rejects ambiguous number encoding %s",
    (encoded) => {
      const parsed = parseSearchParameters(
        declarations,
        new URLSearchParams({ score: encoded }),
      );

      expect(parsed.values).not.toHaveProperty("score");
      expect(parsed.invalid).toContain("score");
    },
  );

  test.each([
    ["0", 0],
    ["+1", 1],
    ["-1", -1],
    ["1.5", 1.5],
    [".5", 0.5],
    ["-.5", -0.5],
  ])("accepts canonical decimal number %s", (encoded, expected) => {
    const parsed = parseSearchParameters(
      { value: { type: "number" } },
      new URLSearchParams({ value: encoded }),
    );

    expect(parsed).toEqual({ values: { value: expected }, invalid: [] });
  });

  test("writes canonical known values while preserving unknown repeated keys", () => {
    const search = writeSearchParameters(
      declarations,
      { interval: "7d", archived: true, limit: 10, tag: ["ui", "api"] },
      new URLSearchParams("foreign=one&foreign=two&interval=1h"),
    );

    expect(search.toString()).toBe(
      "foreign=one&foreign=two&interval=7d&archived=true&limit=10&tag=ui&tag=api",
    );
    expect(parseSearchParameters(declarations, search).values).toMatchObject({
      interval: "7d",
      archived: true,
      limit: 10,
      tag: ["ui", "api"],
    });
    expect(() => writeSearchParameters(
      declarations,
      { interval: "year" },
    )).toThrow('Search parameter interval has an invalid value');
  });

  test("composes declarations from the active route chain and rejects collisions", () => {
    expect(composeSearchParameterDeclarations([
      { id: "root", search: { interval: declarations.interval } },
      { id: "dashboard", search: { tag: declarations.tag } },
    ])).toEqual({ interval: declarations.interval, tag: declarations.tag });

    expect(() => composeSearchParameterDeclarations([
      { id: "root", search: { interval: declarations.interval } },
      { id: "dashboard", search: { interval: declarations.interval } },
    ])).toThrow('redeclares search parameter "interval"');
  });
});
