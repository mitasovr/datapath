export type ActionContext = Readonly<Record<string, unknown>>;

export interface DeclarativeAction {
  readonly type: string;
  readonly [key: string]: unknown;
}

export interface MaterializedAction {
  readonly type: string;
  readonly [key: string]: unknown;
}

export type ActionHandler = (
  action: MaterializedAction,
) => unknown | Promise<unknown>;

const dangerousSegments = new Set(["__proto__", "prototype", "constructor"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function referenceFailure(
  reference: unknown,
  segment: string,
  reason: string,
): never {
  const serialized = JSON.stringify(reference);
  const message = `Cannot resolve action reference ${serialized}: ${reason} at segment "${segment}".`;
  console.warn(message);
  throw new ActionResolutionError(message, reference, segment);
}

function resolveReference(reference: unknown, context: ActionContext): unknown {
  if (!Array.isArray(reference)) {
    return referenceFailure(reference, "$context", "$context must be a non-empty array of strings");
  }
  if (reference.length === 0) {
    return referenceFailure(reference, "<root>", "$context must contain at least one segment");
  }
  for (const segment of reference) {
    if (typeof segment !== "string" || segment.length === 0) {
      return referenceFailure(reference, String(segment), "path segments must be non-empty strings");
    }
  }

  let current: unknown = context;
  for (const segment of reference as string[]) {
    if (dangerousSegments.has(segment)) {
      return referenceFailure(reference, segment, "dangerous path segments are forbidden");
    }
    if ((typeof current !== "object" && typeof current !== "function") || current === null) {
      return referenceFailure(reference, segment, "the parent value is null, undefined, or not an object");
    }
    if (!Object.hasOwn(current, segment)) {
      return referenceFailure(reference, segment, `property "${segment}" is missing`);
    }
    const descriptor = Object.getOwnPropertyDescriptor(current, segment);
    if (!descriptor || descriptor.get || descriptor.set) {
      return referenceFailure(reference, segment, "accessor properties are forbidden");
    }
    current = descriptor.value;
  }
  return current;
}

function materializeObject(
  value: Record<string, unknown>,
  context: ActionContext,
): unknown {
  for (const operator of ["$if", "$eq", "$object"]) {
    if (!Object.hasOwn(value, operator)) continue;
    if (Object.keys(value).length !== 1 || !Array.isArray(value[operator])) {
      return referenceFailure(value, operator, "operator requires a single array argument");
    }
    const args = value[operator] as unknown[];
    if (operator === "$if") {
      if (args.length !== 3) return referenceFailure(value, operator, "expected condition, then, else");
      const condition = resolveValueExpression(args[0], context);
      if (typeof condition !== "boolean") return referenceFailure(value, operator, "condition must be boolean");
      return resolveValueExpression(args[condition ? 1 : 2], context);
    }
    if (operator === "$eq") {
      if (args.length !== 2) return referenceFailure(value, operator, "expected two operands");
      return resolveValueExpression(args[0], context) === resolveValueExpression(args[1], context);
    }
    const result: Record<string, unknown> = {};
    for (const entry of args) {
      if (!Array.isArray(entry) || entry.length !== 2) return referenceFailure(value, operator, "expected key/value pairs");
      const key = resolveValueExpression(entry[0], context);
      if (typeof key !== "string" || !key || dangerousSegments.has(key) || Object.hasOwn(result, key)) {
        return referenceFailure(value, operator, "object key is invalid or duplicated");
      }
      result[key] = resolveValueExpression(entry[1], context);
    }
    return result;
  }
  if (Object.hasOwn(value, "$context")) {
    if (Object.keys(value).length !== 1) {
      return referenceFailure(value.$context, "$context", "context expressions cannot contain extra properties");
    }
    return resolveReference(value.$context, context);
  }
  const unknownOperator = Object.keys(value).find((key) => key.startsWith("$"));
  if (unknownOperator) {
    return referenceFailure(
      value[unknownOperator],
      unknownOperator,
      `unknown expression operator ${JSON.stringify(unknownOperator)}`,
    );
  }

  const result: Record<string, unknown> = {};
  for (const [key, child] of Object.entries(value)) {
    Object.defineProperty(result, key, {
      configurable: true,
      enumerable: true,
      value: resolveValueExpression(child, context),
      writable: true,
    });
  }
  return result;
}

export class ActionResolutionError extends Error {
  readonly reference: unknown;
  readonly segment: string;

  constructor(message: string, reference: unknown, segment: string) {
    super(message);
    this.name = "ActionResolutionError";
    this.reference = reference;
    this.segment = segment;
  }
}

export class ActionDispatchError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ActionDispatchError";
  }
}

export function resolveValueExpression(
  value: unknown,
  context: ActionContext,
): unknown {
  if (Array.isArray(value)) {
    return value.map((child) => resolveValueExpression(child, context));
  }
  if (isRecord(value)) {
    return materializeObject(value, context);
  }
  return value;
}

export class ActionDispatcher {
  private readonly handlers: ReadonlyMap<string, ActionHandler>;

  constructor(handlers: Readonly<Record<string, ActionHandler>>) {
    this.handlers = new Map(Object.entries(handlers));
  }

  async dispatch(action: DeclarativeAction, context: ActionContext): Promise<unknown> {
    const handler = this.handlers.get(action.type);
    if (!handler) {
      throw new ActionDispatchError(`Unknown action type: ${JSON.stringify(action.type)}`);
    }

    const materialized = resolveValueExpression(action, context);
    if (!isRecord(materialized) || typeof materialized.type !== "string") {
      throw new ActionDispatchError("Materialized action must be an object with a string type");
    }
    return handler(materialized as MaterializedAction);
  }
}
