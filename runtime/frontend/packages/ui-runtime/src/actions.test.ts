import { afterEach, describe, expect, test, vi } from "vitest";
import {
  ActionDispatchError,
  ActionDispatcher,
  ActionResolutionError,
  resolveValueExpression,
} from "./actions.ts";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("resolveValueExpression", () => {
  test("builds typed order objects and evaluates only the selected conditional branch", () => {
    const context = { search: { sort: "value", direction: "asc" } };
    expect(resolveValueExpression({ $object: [[{ $context: ["search", "sort"] }, { $context: ["search", "direction"] }]] }, context)).toEqual({ value: "asc" });
    expect(resolveValueExpression({ $if: [{ $eq: [{ $context: ["search", "direction"] }, "asc"] }, "desc", { $context: ["missing"] }] }, context)).toBe("desc");
    expect(() => resolveValueExpression({ $object: [["__proto__", "x"]] }, {})).toThrow();
  });
  test("returns literals recursively without parsing dotted strings", () => {
    const literal = {
      query: "row.uuid",
      enabled: true,
      count: 2,
      empty: null,
      nested: ["open", { sort: "created_at" }],
    };

    expect(resolveValueExpression(literal, {})).toEqual(literal);
    expect(resolveValueExpression("row.uuid", { row: { uuid: "task-1" } }))
      .toBe("row.uuid");
  });

  test("rejects the retired $ref expression operator", () => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);

    expect(() => resolveValueExpression({ $ref: ["row", "uuid"] }, {
      row: { uuid: "task-1" },
    })).toThrow(ActionResolutionError);
    expect(warning).toHaveBeenCalledOnce();
  });

  test("resolves array paths, nested fields, and a field containing a dot", () => {
    const context = {
      row: {
        uuid: "task-1",
        customer: { address: { city: "Sofia" } },
        "customer.name": "Roman",
      },
    };

    expect(resolveValueExpression({ $context: ["row", "uuid"] }, context)).toBe("task-1");
    expect(resolveValueExpression(
      { $context: ["row", "customer", "address", "city"] },
      context,
    )).toBe("Sofia");
    expect(resolveValueExpression({ $context: ["row", "customer.name"] }, context))
      .toBe("Roman");
  });

  test.each([
    [{ $context: ["missing", "uuid"] }, {}, "missing"],
    [{ $context: ["row", "missing"] }, { row: {} }, "missing"],
    [{ $context: ["row", "customer", "uuid"] }, { row: { customer: null } }, "uuid"],
    [{ $context: ["row", "customer", "uuid"] }, { row: { customer: undefined } }, "uuid"],
    [{ $context: [] }, { row: {} }, "<root>"],
    [{ $context: "row.uuid" }, { row: { uuid: "task-1" } }, "$context"],
  ])("warns and throws a controlled error for an unresolved reference", (
    expression,
    context,
    segment,
  ) => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);

    expect(() => resolveValueExpression(expression, context))
      .toThrow(ActionResolutionError);
    expect(warning).toHaveBeenCalledOnce();
    expect(warning.mock.calls[0]?.[0]).toContain(JSON.stringify(expression.$context));
    expect(warning.mock.calls[0]?.[0]).toContain(segment);
  });

  test("reads only own properties", () => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const inherited = Object.create({ uuid: "inherited" }) as Record<string, unknown>;

    expect(() => resolveValueExpression({ $context: ["row", "uuid"] }, { row: inherited }))
      .toThrow(ActionResolutionError);
    expect(warning).toHaveBeenCalledOnce();
  });

  test.each(["__proto__", "prototype", "constructor"])(
    "rejects the dangerous path segment %s",
    (segment) => {
      const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);
      const context = { row: JSON.parse(`{"${segment}": {"polluted": true}}`) };

      expect(() => resolveValueExpression({ $context: ["row", segment, "polluted"] }, context))
        .toThrow(ActionResolutionError);
      expect(warning).toHaveBeenCalledOnce();
      expect(({} as { polluted?: boolean }).polluted).toBeUndefined();
    },
  );
});

describe("ActionDispatcher", () => {
  test("materializes references before invoking the selected handler", async () => {
    const handler = vi.fn(async (action) => action);
    const dispatcher = new ActionDispatcher({ navigate: handler });
    const action = {
      type: "navigate",
      to: {
        route: "details",
        params: { todoId: { $context: ["row", "uuid"] } },
      },
    };

    const result = await dispatcher.dispatch(action, { row: { uuid: "task-1" } });

    expect(handler).toHaveBeenCalledOnce();
    expect(handler).toHaveBeenCalledWith({
      type: "navigate",
      to: { route: "details", params: { todoId: "task-1" } },
    });
    expect(result).toEqual(handler.mock.calls[0]?.[0]);
  });

  test("rejects an unknown action type", async () => {
    const dispatcher = new ActionDispatcher({});

    await expect(dispatcher.dispatch({ type: "reload" }, {}))
      .rejects.toThrow(ActionDispatchError);
  });

  test("does not invoke a handler when reference resolution fails", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const handler = vi.fn();
    const dispatcher = new ActionDispatcher({ navigate: handler });

    await expect(dispatcher.dispatch({
      type: "navigate",
      to: { route: "details", params: { todoId: { $context: ["row", "uuid"] } } },
    }, { row: {} })).rejects.toThrow(ActionResolutionError);
    expect(handler).not.toHaveBeenCalled();
  });
});
