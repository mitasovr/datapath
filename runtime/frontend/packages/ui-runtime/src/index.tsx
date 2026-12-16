import { ResourceWorker, resourceWorkerProps } from "./resource-worker-view";
import { discoverBrowserProviders, selectBrowserProvider, type BrowserProvider } from "./browser-discovery.js";
import { GraphqlResourceIdsContext } from "./graphql-resource-ids.js";
import type { ReadPhysicalRecords } from "./table-browser-query.js";
export { GraphqlResourceIdsContext, ResourceScopeContext } from "./graphql-resource-ids.js";
import { CatalogResource, type CatalogActions } from "./table-browser-catalog.js";
import { openBrowserTable, TableBrowserView, type TableBrowserSearch } from "./table-browser.js";
import { sqliteLike } from "./like.js";
import React, {
  Children,
  createContext,
  type FormEvent,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentProps,
  type PropsWithChildren,
  type ReactNode,
} from "react";
import { defineCatalog } from "@json-render/core";
import { defineRegistry, JSONUIProvider, Renderer } from "@json-render/react";
import { schema } from "@json-render/react/schema";
import { calendarPeriod, containsCalendarDay } from "./calendar-period.js";
import embed, { type VisualizationSpec } from "vega-embed";
import { v5 as uuidv5 } from "uuid";
import { z } from "zod";
import { graphqlDataSourceSchema } from "@datapath/contracts";
import type {
  CompiledQuery,
  CompiledResource,
  GraphqlDataSource,
  SearchParameterDeclarations,
} from "@datapath/contracts";
import {
  TASK_STATUSES,
  TaskTracker as TaskTrackerView,
  type TaskStatus,
  type TaskTimelineRecord,
  type TaskTrackerInterval,
} from "./task-tracker.js";
import {
  ActionDispatcher,
  resolveValueExpression,
  type ActionContext,
  type DeclarativeAction,
} from "./actions.js";
import {
  createNavigateActionHandler,
  NavigationError,
} from "./navigate.js";
import {
  createBrowserRouterAdapter,
  composeResourceRoutes,
  matchRouteTree,
  type ResourceCatalog,
  type RouterAdapter,
  type RouteMatch,
  type RuntimeRouteNode,
} from "./router.js";
import {
  composeSearchParameterDeclarations,
  parseSearchParameters,
} from "./search-params.js";
import { createUpdateSearchActionHandler } from "./update-search.js";

export {
  composeResourceRoutes,
  createBrowserRouterAdapter,
  matchRouteTree,
  notifyRouterLocationChange,
  ROUTER_LOCATION_CHANGE_EVENT,
} from "./router.js";
export type {
  ResourceCatalog,
  RouteMatch,
  RouterAdapter,
  RouterLocation,
  RuntimeRouteNode,
} from "./router.js";
export { createNavigateActionHandler, NavigationError } from "./navigate.js";
export {
  composeSearchParameterDeclarations,
  parseSearchParameters,
  writeSearchParameters,
} from "./search-params.js";
export type { ParsedSearchParameters } from "./search-params.js";
export { createUpdateSearchActionHandler } from "./update-search.js";

export {
  ActionDispatchError,
  ActionDispatcher,
  ActionResolutionError,
  resolveValueExpression,
} from "./actions.js";
export type {
  ActionContext,
  ActionHandler,
  DeclarativeAction,
  MaterializedAction,
} from "./actions.js";

const navigateActionSchema = z.object({
  type: z.literal("navigate"),
  to: z.object({
    route: z.string().min(1).optional(),
    resource: z.string().min(1).optional(),
    params: z.record(z.string(), z.unknown()).optional(),
    search: z.record(z.string(), z.unknown()).optional(),
    history: z.enum(["push", "replace"]).optional(),
    hash: z.unknown().optional(),
  }).strict().refine((target) => target.route !== undefined || target.resource !== undefined),
}).strict();

const updateSearchActionSchema = z.object({
  type: z.literal("updateSearch"),
  set: z.record(z.string(), z.unknown()).optional(),
  remove: z.array(z.string().min(1)).optional(),
  history: z.enum(["push", "replace"]).optional(),
}).strict();

const declarativeActionSchema = z.union([
  navigateActionSchema,
  updateSearchActionSchema,
  z.object({ type: z.literal("refreshQueries"), queryIds: z.array(z.string().min(1)).min(1).optional() }).strict(),
]);

const calendarFilterSchema = z.object({
  parameter: z.string().min(1),
  field: z.string().min(1),
});

const chartPropsSchema = z.object({
  spec: z.record(z.string(), z.unknown()),
  data: graphqlDataSourceSchema,
  onMarkClick: navigateActionSchema.optional(),
  calendarFilter: calendarFilterSchema.optional(),
});

type ChartProps = z.infer<typeof chartPropsSchema>;

const tablePropsSchema = graphqlDataSourceSchema.and(z.object({
  columns: z.array(
    z.object({
      field: z.string().min(1),
      label: z.string().min(1),
      format: z.enum(["text", "number", "datetime", "link"]).optional(),
    }),
  ).min(1),
  rowAction: declarativeActionSchema.optional(),
  rowSelection: z.object({
    parameter: z.string().min(1),
    valueField: z.string().min(1),
    history: z.enum(["push", "replace"]).optional(),
  }).strict().optional(),
  rowActions: z.array(z.object({
    label: z.string().min(1),
    action: declarativeActionSchema,
  }).strict()).min(1).optional(),
}));

type TableProps = z.infer<typeof tablePropsSchema>;

const todoListPropsSchema = graphqlDataSourceSchema.and(z.object({
  mutationEndpoint: z.string().min(1),
}));

const queryPropsSchema = z.object({
  queryId: z.string().min(1),
  endpoint: z.string().min(1),
  variables: z.record(z.string(), z.unknown()).optional(),
  parameterBindings: z.record(z.string().min(1), z.string().min(1)).optional(),
  resultSelector: z.array(z.string().min(1)).min(1),
  as: z.string().min(1),
}).superRefine((value, context) => {
  for (const name of Object.keys(value.parameterBindings ?? {})) {
    if (Object.hasOwn(value.variables ?? {}, name)) {
      context.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["parameterBindings", name],
        message: `GraphQL variable ${JSON.stringify(name)} cannot be declared in both variables and parameterBindings`,
      });
    }
  }
});

type QueryProps = z.infer<typeof queryPropsSchema>;

const forEachPropsSchema = z.object({
  items: z.unknown(),
  as: z.string().min(1),
  indexAs: z.string().min(1).optional(),
  itemKey: z.array(z.string().min(1)).min(1).optional(),
  calendarFilter: calendarFilterSchema.optional(),
  filters: z.array(z.object({
    field: z.string().min(1),
    value: z.unknown(),
    match: z.enum(["equals", "includes", "notEquals"]).optional(),
  })).optional(),
});

type ForEachProps = z.infer<typeof forEachPropsSchema>;

const activeFiltersPropsSchema = z.object({
  label: z.string(),
  removeLabel: z.string(),
  clearLabel: z.string(),
  filters: z.array(z.object({ parameter: z.string().min(1), label: z.string() })).min(1),
});

type ActiveFiltersProps = z.infer<typeof activeFiltersPropsSchema>;

const pageFilterOptionSchema = z.object({
  value: z.union([z.string().min(1), z.number(), z.boolean()]),
  label: z.string(),
}).strict();

const pageFilterOptionSourceSchema = graphqlDataSourceSchema.and(z.object({
  valueField: z.string().min(1),
  labelField: z.string().min(1),
  descriptionField: z.string().min(1).optional(),
  countField: z.string().min(1).optional(),
}));

const pageFilterPropsSchema = z.object({
  control: z.enum(["text", "select", "multi-select", "boolean", "date"]),
  parameter: z.string().min(1),
  label: z.string(),
  options: z.array(pageFilterOptionSchema).min(1).optional(),
  optionSource: pageFilterOptionSourceSchema.optional(),
  placeholder: z.string().optional(),
  clearable: z.boolean().optional(),
  disabled: z.boolean().optional(),
  history: z.enum(["push", "replace"]).optional(),
}).strict().superRefine((props, context) => {
  const usesOptions = props.control === "select" || props.control === "multi-select";
  if (usesOptions && Boolean(props.options) === Boolean(props.optionSource)) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["options"],
      message: `${props.control} requires exactly one of options or optionSource`,
    });
  }
  if (!usesOptions && (props.options || props.optionSource)) {
    context.addIssue({ code: z.ZodIssueCode.custom, path: ["options"], message: `${props.control} does not accept options or optionSource` });
  }
  const encoded = (props.options ?? []).map((option) => String(option.value));
  if (new Set(encoded).size !== encoded.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, path: ["options"], message: "option values must have unique URL encodings" });
  }
});

type PageFilterProps = z.infer<typeof pageFilterPropsSchema>;

type PageFilterOption = z.infer<typeof pageFilterOptionSchema> & {
  description?: string;
  count?: string | number;
  unavailable?: boolean;
};

const pageDateRangeFilterPropsSchema = z.object({
  label: z.string(),
  startParameter: z.string().min(1),
  endParameter: z.string().min(1),
  clearable: z.boolean().optional(),
  disabled: z.boolean().optional(),
  history: z.enum(["push", "replace"]).optional(),
}).strict().refine((props) => props.startParameter !== props.endParameter, {
  message: "Date range parameters must be different",
});

type PageDateRangeFilterProps = z.infer<typeof pageDateRangeFilterPropsSchema>;

interface TodoItem {
  id: string;
  title: string;
  completed: boolean;
}

const columnSizeSchema = z.string().regex(/^\d+(?:\.\d+)?(?:px|%)$/);
const twoColumnLayoutPropsSchema = z.object({
  sidebarWidth: z.number().int().min(160).max(480).optional(),
  columns: z.tuple([columnSizeSchema, columnSizeSchema]).optional(),
}).refine((props) => props.sidebarWidth !== undefined || props.columns !== undefined, {
  message: "TwoColumnLayout requires sidebarWidth or columns",
});

const catalog = defineCatalog(schema, {
  components: {
    TwoColumnLayout: {
      props: twoColumnLayoutPropsSchema,
      description: "A two-column layout sized with a sidebar width or px/% columns",
    },
    Sidebar: {
      props: z.object({
        label: z.string(),
      }),
      description: "Reserved navigation area",
    },
    Navigation: {
      props: z.object({
        title: z.string(),
      }),
      description: "Primary navigation tree",
    },
    NavigationGroup: {
      props: z.object({
        label: z.string(),
      }),
      description: "A labelled group of navigation items",
    },
    NavigationItem: {
      props: z.object({
        label: z.string(),
        active: z.boolean().optional(),
        action: declarativeActionSchema.optional(),
      }),
      description: "A navigation destination",
    },
    Main: {
      props: z.object({}),
      description: "Main content area",
    },
    Card: {
      props: z.object({
        title: z.string(),
        focusOnMount: z.boolean().optional(),
      }),
      description: "A titled content surface",
    },
    TableBrowserQuery: {
      props: z.discriminatedUnion("mode", [
        z.object({ mode: z.literal("discover"), as: z.string().min(1) }).strict(),
        z.object({
          mode: z.literal("query"),
          resource: z.unknown().optional(),
          table: z.unknown().optional(),
          variables: z.unknown().optional(),
          as: z.string().min(1).optional(),
        }).strict(),
      ]),
      description: "Published table-browser providers and their physical records",
    },
    TableBrowserCatalog: {
      props: z.object({}).strict(),
      description: "A lazily loaded catalog of published tables",
    },
    TableBrowser: {
      props: z.object({
        queryPrefix: z.string().min(1).optional(),
        browseRoute: z.string().min(1).optional(),
        tableAliases: z.record(z.string().min(1), z.string().min(1)).optional(),
        recordKeyColumns: z.record(z.string().min(1), z.string().min(1)).optional(),
      }).strict(),
      description: "An engineering workspace for published SQLite tables",
    },
    TaskTracker: { props: chartPropsSchema, description: "A GraphQL-backed task tracker" },
    ResourceWorker: { props: resourceWorkerProps, description: "A resource script running in a dedicated worker" },
    Vega: { props: chartPropsSchema, description: "A native Vega chart" },
    VegaLite: { props: chartPropsSchema, description: "A Vega-Lite chart" },
    DataTable: {
      props: tablePropsSchema,
      description: "A table populated by a declared GraphQL operation",
    },
    Table: { props: z.object({ density: z.literal("compact").optional() }), description: "A composable table" },
    TableHead: { props: z.object({}), description: "Table header group" },
    TableBody: { props: z.object({}), description: "Table body group" },
    TableRow: { props: z.object({ selected: z.unknown().optional() }), description: "Table row with optional selected state" },
    TableHeader: { props: z.object({ sort: z.unknown().optional() }), description: "Column header with controlled aria-sort" },
    TableCell: {
      props: z.object({
        value: z.unknown().optional(), format: z.enum(["text", "number", "datetime", "link"]).optional(),
        action: declarativeActionSchema.optional(), actionLabel: z.unknown().optional(), actionHint: z.string().optional(),
        expanded: z.unknown().optional(), selected: z.unknown().optional(), focusKey: z.unknown().optional(),
      }),
      description: "Table cell containing a value, action or child components",
    },
    ActionButton: {
      props: z.object({ label: z.string(), action: declarativeActionSchema, pressed: z.unknown().optional(), disabled: z.unknown().optional() }),
      description: "Button dispatching a declared action",
    },
    Toolbar: { props: z.object({ label: z.string().optional() }), description: "Responsive group of controls" },
    ActionGroup: { props: z.object({ label: z.string() }), description: "Labeled group of related action buttons" },
    TodoList: {
      props: todoListPropsSchema,
      description: "A todo list populated by a declared GraphQL operation",
    },
    Query: {
      props: queryPropsSchema,
      description: "A GraphQL value published to descendant component context",
    },
    Text: {
      props: z.object({ value: z.unknown() }),
      description: "A scalar value rendered as text",
    },
    ForEach: {
      props: forEachPropsSchema,
      description: "A repeated child template scoped to each array item",
    },
    ActiveFilters: { props: activeFiltersPropsSchema, description: "Removable active URL filters" },
    PageFilter: {
      props: pageFilterPropsSchema,
      description: "A controlled filter backed by one declared page parameter",
    },
    PageDateRangeFilter: {
      props: pageDateRangeFilterPropsSchema,
      description: "A controlled date range backed by two declared page parameters",
    },
    Form: {
      props: z.object({
        ariaLabel: z.string(),
        endpoint: z.string().min(1),
        onSuccess: declarativeActionSchema.optional(),
        initialValues: z.record(z.string(), z.unknown()).optional(),
      }),
      description: "A form that submits its named child fields",
    },
    FieldGroup: {
      props: z.object({}),
      description: "An entity boundary for a grouped form submission",
    },
    TextInput: {
      props: z.object({
        name: z.string().min(1),
        label: z.string(),
        placeholder: z.string().optional(),
        required: z.boolean().optional(),
        defaultValue: z.unknown().optional(),
      }),
      description: "A labelled text input",
    },
    Details: { props: z.object({ label: z.string(), open: z.unknown().optional(), onToggle: declarativeActionSchema.optional() }), description: "Inline disclosure with declarative children" },
    SelectInput: { props: z.object({ name: z.string().min(1), label: z.string(), defaultValue: z.unknown().optional(), options: z.array(z.object({ value: z.string(), label: z.string() })).min(1).optional(), optionsFrom: z.unknown().optional() }).refine((props) => (props.options === undefined) !== (props.optionsFrom === undefined)), description: "Named select for declarative forms" },
    MatchPreview: { props: z.object({ items: z.unknown(), field: z.string(), matchType: z.unknown(), pattern: z.unknown(), scope: z.record(z.string(), z.unknown()).optional(), label: z.string().optional() }), description: "SQLite LIKE or literal preview over supplied complete data" },
    FileInput: {
      props: z.object({
        name: z.string().min(1),
        label: z.string(),
        accept: z.string().optional(),
        required: z.boolean().optional(),
        multiple: z.boolean().optional(),
      }),
      description: "A labelled file input",
    },
    HiddenInput: {
      props: z.object({
        name: z.string().min(1),
        value: z.unknown(),
      }),
      description: "A hidden form value",
    },
    UUIDInput: {
      props: z.object({
        name: z.string().min(1),
        seed: z.string().min(1),
      }),
      description: "A hidden UUID derived from the current form namespace and a seed",
    },
    SubmitButton: {
      props: z.object({
        label: z.string(),
      }),
      description: "A form submit button",
    },
    TodoSummary: {
      props: z.object({}),
      description: "A completion summary for the nearest TodoList",
    },
    TodoItems: {
      props: z.object({
        emptyMessage: z.string(),
      }),
      description: "Todo rows for the nearest TodoList",
    },
    EmptyState: {
      props: z.object({message: z.string()}),
      description: "A clear no-data state",
    },
    Outlet: {
      props: z.object({}),
      description: "The active child route interface",
    },
  },
  actions: {},
});

interface RuntimeDeclarations {
  workerFormTypes?: readonly string[];
  resourceId?: string;
  queries: Record<string, CompiledQuery>;
}

const RuntimeContext = createContext<RuntimeDeclarations>({
  queries: {},
});

const RouteOutletContext = createContext<ReactNode>(null);

interface ActionRuntimeValue {
  context: ActionContext;
  searchParameters: SearchParameterDeclarations;
  dispatch(action: DeclarativeAction, context?: ActionContext): Promise<unknown>;
}

const ActionRuntimeContext = createContext<ActionRuntimeValue | undefined>(undefined);

const FormUUIDContext = createContext<string | undefined>(undefined);

function randomUUID() {
  if (!globalThis.crypto?.randomUUID) {
    throw new Error("Secure UUID generation is unavailable in this browser");
  }
  return globalThis.crypto.randomUUID();
}

type FormControl = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

function controlEntries(controls: FormControl[]): [string, FormDataEntryValue][] {
  return controls.flatMap((control): [string, FormDataEntryValue][] => {
    if (!control.name || control.disabled) return [];
    if (control instanceof HTMLInputElement) {
      if (["button", "reset", "submit"].includes(control.type)) return [];
      if (["checkbox", "radio"].includes(control.type) && !control.checked) return [];
      if (control.type === "file") {
        return [...(control.files ?? [])].map((file) => [control.name, file]);
      }
    }
    if (control instanceof HTMLSelectElement && control.multiple) {
      return [...control.selectedOptions].map((option) => [control.name, option.value]);
    }
    return [[control.name, control.value]];
  });
}

function TwoColumnLayout({
  props,
  children,
}: {
  props: z.infer<typeof twoColumnLayoutPropsSchema>;
  children?: ReactNode;
}) {
  const columns = Children.toArray(children);
  const template = props.columns
    ? props.columns.map((size) => (
      size.endsWith("%") ? `minmax(0, ${size.slice(0, -1)}fr)` : size
    )).join(" ")
    : `${props.sidebarWidth}px minmax(0, 1fr)`;
  return (
    <div
      className={props.columns ? "dp-two-column" : "dp-shell"}
      style={{ gridTemplateColumns: template }}
    >
      {columns}
    </div>
  );
}

function Sidebar({
  props,
  children,
}: PropsWithChildren<{ props: { label: string } }>) {
  return (
    <aside className="dp-sidebar" aria-label={props.label}>
      {children}
    </aside>
  );
}

function Navigation({
  props,
  children,
}: PropsWithChildren<{ props: { title: string } }>) {
  return (
    <nav className="dp-navigation" aria-label={props.title}>
      <div className="dp-navigation-title">{props.title}</div>
      <div className="dp-navigation-tree">{children}</div>
    </nav>
  );
}

function NavigationGroup({
  props,
  children,
}: PropsWithChildren<{ props: { label: string } }>) {
  return (
    <section className="dp-navigation-group">
      <h2>{props.label}</h2>
      <div className="dp-navigation-group-items">{children}</div>
    </section>
  );
}

function NavigationItem({
  props,
}: {
  props: { label: string; active?: boolean; action?: DeclarativeAction };
}) {
  const runtime = useContext(ActionRuntimeContext);
  const [error, setError] = useState<string>();
  const className = `dp-navigation-item${props.active ? " dp-navigation-item-active" : ""}`;

  if (!props.action) {
    return (
      <div
        className={className}
        aria-current={props.active ? "page" : undefined}
      >
        {props.label}
      </div>
    );
  }

  async function activate() {
    setError(undefined);
    try {
      if (!runtime) throw new NavigationError("Action runtime is unavailable");
      await runtime.dispatch(props.action!);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  return (
    <>
      <button
        type="button"
        className={className}
        aria-current={props.active ? "page" : undefined}
        onClick={() => void activate()}
      >
        {props.label}
      </button>
      {error ? <div className="dp-error" role="alert">{error}</div> : null}
    </>
  );
}

function Main({ children }: PropsWithChildren) {
  return <main className="dp-main">{children}</main>;
}

const lastCellTrigger = new WeakMap<Document, HTMLButtonElement>();

function restoreCardTrigger(card: HTMLElement, trigger: HTMLElement) {
  const { ownerDocument } = card;
  const key = trigger.dataset.focusKey;
  function restore() {
    const active = ownerDocument.activeElement;
    if (active && active !== ownerDocument.body && !card.contains(active)) return true;
    const target = trigger.isConnected ? trigger : key
      ? Array.from(ownerDocument.querySelectorAll<HTMLButtonElement>(".dp-cell-action[data-focus-key]"))
        .find(button => button.dataset.focusKey === key)
      : undefined;
    if (!target || target.getClientRects().length === 0) return false;
    target.focus();
    return true;
  }
  setTimeout(() => {
    if (restore() || !key) return;
    const observer = new MutationObserver(() => {
      if (restore()) observer.disconnect();
    });
    observer.observe(ownerDocument.body, { childList: true, subtree: true });
    setTimeout(() => observer.disconnect(), 2000);
  }, 0);
}

function Card({ props, children }: PropsWithChildren<{ props: { title: string; focusOnMount?: boolean } }>) {
  const heading = useRef<HTMLHeadingElement>(null);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    const section = card.current;
    const title = heading.current;
    if (!props.focusOnMount || !section || !title) return;
    const { ownerDocument } = section;
    const active = ownerDocument.activeElement;
    const trigger = active instanceof HTMLElement && active !== ownerDocument.body && !section.contains(active)
      ? active : lastCellTrigger.get(ownerDocument);
    title.focus();
    if (trigger) return () => restoreCardTrigger(section, trigger);
  }, [props.focusOnMount]);
  return (
    <section className="dp-card" ref={card}>
      <header className="dp-card-header">
        <h1 ref={heading} tabIndex={props.focusOnMount ? -1 : undefined}>{props.title}</h1>
      </header>
      <div className="dp-card-body">{children}</div>
    </section>
  );
}

function EmptyState({ props }: { props: { message: string } }) {
  return <div className="dp-empty">{props.message}</div>;
}

function Outlet() {
  return useContext(RouteOutletContext);
}

function readResultPath(value: unknown, path: string[]): unknown {
  return path.reduce<unknown>((current, segment) => {
    if (typeof current !== "object" || current === null || Array.isArray(current)) {
      return undefined;
    }
    return (current as Record<string, unknown>)[segment];
  }, value);
}

type GraphqlVariableSource = {
  variables?: Record<string, unknown>;
  parameterBindings?: Record<string, string>;
};

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(",")}]`;
  if (typeof value === "object" && value !== null) {
    return `{${Object.entries(value as Record<string, unknown>)
      .filter(([, item]) => item !== undefined)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([key, item]) => `${JSON.stringify(key)}:${stableJson(item)}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
}

function resolveGraphqlVariables(
  data: GraphqlVariableSource,
  runtime: ActionRuntimeValue | undefined,
): Record<string, unknown> {
  const variables = resolveValueExpression(data.variables ?? {}, runtime?.context ?? {}) as Record<string, unknown>;
  for (const [variableName, parameterName] of Object.entries(data.parameterBindings ?? {})) {
    if (Object.hasOwn(data.variables ?? {}, variableName)) {
      throw new Error(
        `GraphQL variable ${JSON.stringify(variableName)} cannot be declared in both variables and parameterBindings`,
      );
    }
    if (!runtime?.searchParameters[parameterName]) {
      throw new Error(`Unknown page parameter ${JSON.stringify(parameterName)} in parameterBindings`);
    }
    variables[variableName] = (runtime.context.search as Record<string, unknown> | undefined)?.[parameterName];
  }
  return variables;
}

function useGraphqlVariables(data: GraphqlVariableSource) {
  const runtime = useContext(ActionRuntimeContext);
  return useMemo(() => {
    try {
      const variables = resolveGraphqlVariables(data, runtime);
      return { variables, identity: stableJson(variables), error: undefined };
    } catch (reason) {
      const error = reason instanceof Error ? reason.message : String(reason);
      return { variables: {}, identity: `error:${error}`, error };
    }
  }, [data.parameterBindings, data.variables, runtime]);
}

const QUERY_REFRESH_EVENT = "datapath:refresh-queries";

function useQueryRefresh(queryId: string | undefined) {
  const runtime = useContext(ActionRuntimeContext);
  const resourceId = (runtime?.context.resource as { id?: string } | undefined)?.id;
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<{ resourceId: string; queryIds?: string[] }>).detail;
      if (detail.resourceId === resourceId && (!detail.queryIds || (queryId && detail.queryIds.includes(queryId)))) setRevision((value) => value + 1);
    };
    window.addEventListener(QUERY_REFRESH_EVENT, listener);
    return () => window.removeEventListener(QUERY_REFRESH_EVENT, listener);
  }, [resourceId, queryId]);
  return revision;
}

async function fetchGraphqlValue(
  endpoint: string, document: string, variables: Record<string, unknown> | undefined,
  resultSelector: string[], signal: AbortSignal,
) {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query: document, variables }),
    signal,
  });
  if (!response.ok) {
    throw new Error(`GraphQL request failed with status ${response.status}`);
  }
  const payload: unknown = await response.json();
  if (
    typeof payload === "object" &&
    payload !== null &&
    Array.isArray((payload as { errors?: unknown }).errors)
  ) {
    const firstError = (payload as { errors: Array<{ message?: string }> }).errors[0];
    throw new Error(firstError?.message ?? "GraphQL returned an error");
  }
  const selected = readResultPath(payload, resultSelector);
  if (selected === undefined) {
    throw new Error(
      `GraphQL resultSelector did not resolve a value: ${resultSelector.join(".")}`,
    );
  }
  return selected;
}

function useGraphqlValue(data: QueryProps, query: CompiledQuery | undefined, currentRequestOnly = false) {
  const resolved = useGraphqlVariables(data);
  const refreshRevision = useQueryRefresh(query?.id);
  const request = useMemo(() => ({}), [data.endpoint, data.resultSelector, query, resolved.identity, refreshRevision]);
  const [settled, setSettled] = useState<{ request: object; value?: unknown; error?: string }>();

  useEffect(() => {
    if (!query) return;
    const abortController = new AbortController();
    setSettled(undefined);
    if (resolved.error) {
      setSettled({ request, error: resolved.error });
      return;
    }

    async function load() {
      const selected = await fetchGraphqlValue(
        data.endpoint, query!.document, resolved.variables, data.resultSelector, abortController.signal,
      );
      if (!abortController.signal.aborted) {
        setSettled({ request, value: selected });
      }
    }

    load().catch((reason: unknown) => {
      if (!abortController.signal.aborted) {
        setSettled({ request, error: reason instanceof Error ? reason.message : String(reason) });
      }
    });
    return () => abortController.abort();
  }, [request]);

  const result = !currentRequestOnly || settled?.request === request ? settled : undefined;
  return { value: result?.value, loaded: result !== undefined && result.error === undefined, error: result?.error };
}

function Query({ props, children }: PropsWithChildren<{ props: QueryProps }>) {
  const parentRuntime = useContext(ActionRuntimeContext);
  const { queries } = useContext(RuntimeContext);
  const query = queries[props.queryId];
  const { value, loaded, error } = useGraphqlValue(props, query);

  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.queryId}</div>;
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!loaded) return <div className="dp-loading">Loading…</div>;
  if (value === null) return <div className="dp-empty">Record not found.</div>;

  const context = { ...(parentRuntime?.context ?? {}), [props.as]: value };
  const runtime: ActionRuntimeValue = {
    context,
    searchParameters: parentRuntime?.searchParameters ?? {},
    dispatch: (action, localContext = {}) => {
      if (!parentRuntime) {
        return Promise.reject(new Error("Action runtime is unavailable"));
      }
      return parentRuntime.dispatch(action, { [props.as]: value, ...localContext });
    },
  };
  return <ActionRuntimeContext.Provider value={runtime}>{children}</ActionRuntimeContext.Provider>;
}

function Text({ props }: { props: { value: unknown } }) {
  const runtime = useContext(ActionRuntimeContext);
  const value = resolveValueExpression(props.value, runtime?.context ?? {});
  if (value === null || value === undefined) return null;
  if (!["string", "number", "boolean"].includes(typeof value)) {
    return <div className="dp-error" role="alert">Text value must be a scalar</div>;
  }
  return <span>{String(value)}</span>;
}

function filterCompatibilityError(
  props: PageFilterProps,
  declarations: SearchParameterDeclarations,
): string | undefined {
  const declaration = declarations[props.parameter];
  if (!declaration) return `Unknown page parameter ${JSON.stringify(props.parameter)}`;
  if (props.control === "multi-select" && declaration.type !== "array") {
    return `Page parameter ${JSON.stringify(props.parameter)} must be an array for multi-select`;
  }
  if (props.control !== "multi-select" && declaration.type === "array") {
    return `Page parameter ${JSON.stringify(props.parameter)} cannot be an array for ${props.control}`;
  }
  if (props.control === "boolean" && declaration.type !== "boolean") {
    return `Page parameter ${JSON.stringify(props.parameter)} must be boolean`;
  }
  if ((props.control === "text" || props.control === "date") && declaration.type !== "string") {
    return `Page parameter ${JSON.stringify(props.parameter)} must be string`;
  }
  return undefined;
}

const emptyPageFilterOptionSource: GraphqlDataSource = {
  source: "graphql",
  queryId: "",
  endpoint: "",
  resultPath: ["data"],
};

function optionScalar(value: unknown, field: string, rowIndex: number): string | number | boolean {
  if (!["string", "number", "boolean"].includes(typeof value)) {
    throw new Error(`PageFilter option ${field} must resolve to a scalar at row ${rowIndex}`);
  }
  return value as string | number | boolean;
}

function mapPageFilterOptions(
  rows: Array<Record<string, unknown>>,
  source: NonNullable<PageFilterProps["optionSource"]>,
): PageFilterOption[] {
  const options = rows.map((row, index) => {
    if (typeof row !== "object" || row === null || Array.isArray(row)) {
      throw new Error(`PageFilter option row ${index} must be an object`);
    }
    const value = optionScalar(row[source.valueField], "valueField", index);
    const label = String(optionScalar(row[source.labelField], "labelField", index));
    const descriptionValue = source.descriptionField ? row[source.descriptionField] : undefined;
    const countValue = source.countField ? row[source.countField] : undefined;
    const description = descriptionValue === undefined || descriptionValue === null
      ? undefined
      : String(optionScalar(descriptionValue, "descriptionField", index));
    const countScalar = countValue === undefined || countValue === null
      ? undefined
      : optionScalar(countValue, "countField", index);
    const count = typeof countScalar === "boolean" ? String(countScalar) : countScalar;
    return { value, label, description, count };
  });
  const encoded = options.map((option) => String(option.value));
  if (new Set(encoded).size !== encoded.length) {
    throw new Error("PageFilter option values must have unique URL encodings");
  }
  return options;
}

function usePageFilterOptions(props: PageFilterProps): {
  options: PageFilterOption[];
  loading: boolean;
  error: string | undefined;
} {
  const { queries } = useContext(RuntimeContext);
  const source = props.optionSource;
  const query = source ? queries[source.queryId] : undefined;
  const result = useGraphqlRows(source ?? emptyPageFilterOptionSource, query);

  return useMemo(() => {
    if (!source) return { options: props.options ?? [], loading: false, error: undefined };
    if (!query) {
      return { options: [], loading: false, error: `Unknown query: ${source.queryId}` };
    }
    if (result.error) return { options: [], loading: false, error: result.error };
    if (!result.rows) return { options: [], loading: true, error: undefined };
    try {
      return { options: mapPageFilterOptions(result.rows, source), loading: false, error: undefined };
    } catch (reason) {
      return {
        options: [],
        loading: false,
        error: reason instanceof Error ? reason.message : String(reason),
      };
    }
  }, [props.options, query, result.error, result.rows, source]);
}

function ActiveFilters({ props }: { props: ActiveFiltersProps }) {
  const runtime = useContext(ActionRuntimeContext);
  const [error, setError] = useState<string>();
  const search = runtime?.context.search as Record<string, unknown> | undefined;
  const active = props.filters.flatMap((filter) => {
    const value = search?.[filter.parameter];
    return typeof value === "string" && value !== "" ? [{ ...filter, value }] : [];
  });
  if (active.length === 0) return null;

  function remove(parameters: string[]) {
    setError(undefined);
    void runtime?.dispatch({ type: "updateSearch", remove: parameters })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason)));
  }

  return <div className="dp-active-filters" role="group" aria-label={props.label}>
    <span className="dp-active-filters-label">{props.label}</span>
    {active.map(({ parameter, label, value }) => (
      <button className="dp-filter-chip" key={parameter} type="button"
        aria-label={`${props.removeLabel} ${label}: ${value}`}
        onClick={() => remove([parameter])}>
        <span>{label}: <strong>{value}</strong></span>
        <span aria-hidden="true">×</span>
      </button>
    ))}
    <button className="dp-filter-clear" type="button"
      onClick={() => remove(active.map(({ parameter }) => parameter))}>{props.clearLabel}</button>
    {error ? <span className="dp-error" role="alert">{error}</span> : null}
  </div>;
}

function PageFilter({ props }: { props: PageFilterProps }) {
  const runtime = useContext(ActionRuntimeContext);
  const id = useId();
  const [operationError, setOperationError] = useState<string>();
  const optionState = usePageFilterOptions(props);
  if (!runtime) return <div className="dp-error" role="alert">Action runtime is unavailable</div>;
  const declarationError = filterCompatibilityError(props, runtime.searchParameters);
  if (declarationError) return <div className="dp-error" role="alert">{declarationError}</div>;
  const search = runtime.context.search as Record<string, unknown> | undefined;
  const current = search?.[props.parameter];
  const history = props.history ?? (props.control === "text" ? "replace" : "push");
  const selectedValues = Array.isArray(current)
    ? current
    : current === undefined || current === null ? [] : [current];
  const availableValues = new Set(optionState.options.map((option) => String(option.value)));
  const unavailableOptions: PageFilterOption[] = selectedValues
    .filter((value) => !availableValues.has(String(value)))
    .map((value) => ({ value: value as string | number | boolean, label: `${String(value)} (unavailable)`, unavailable: true }));
  const options = [...optionState.options, ...unavailableOptions];

  function update(value: unknown, remove = false) {
    setOperationError(undefined);
    void runtime!.dispatch({
      type: "updateSearch",
      ...(remove ? { remove: [props.parameter] } : { set: { [props.parameter]: value } }),
      history,
    }).catch((reason: unknown) => {
      setOperationError(reason instanceof Error ? reason.message : String(reason));
    });
  }

  const clear = props.clearable ? (
    <button
      type="button"
      className="dp-filter-clear"
      aria-label={`Clear ${props.label}`}
      disabled={props.disabled}
      onClick={() => update(undefined, true)}
    >
      Clear
    </button>
  ) : null;

  let control: ReactNode;
  if (props.control === "boolean") {
    control = (
      <label className="dp-filter-checkbox" htmlFor={id}>
        <input
          id={id}
          type="checkbox"
          checked={current === true}
          disabled={props.disabled}
          onChange={(event) => update(event.currentTarget.checked)}
        />
        <span>{props.label}</span>
      </label>
    );
  } else if (props.control === "select" || props.control === "multi-select") {
    const selected = Array.isArray(current) ? current.map(String) : [];
    control = (
      <label className="dp-field" htmlFor={id}>
        <span>{props.label}</span>
        <select
          id={id}
          multiple={props.control === "multi-select"}
          value={props.control === "multi-select" ? selected : current === undefined ? "" : String(current)}
          disabled={props.disabled || optionState.loading}
          onChange={(event) => {
            if (props.control === "multi-select") {
              const encoded = [...event.currentTarget.selectedOptions].map((option) => option.value);
              const values = encoded.map((value) => options.find((option) => String(option.value) === value)!.value);
              update(values, values.length === 0);
              return;
            }
            if (event.currentTarget.value === "") {
              update(undefined, true);
              return;
            }
            update(options.find((option) => String(option.value) === event.currentTarget.value)!.value);
          }}
        >
          {props.control === "select" ? <option value="" disabled={!props.clearable}>—</option> : null}
          {options.map((option) => (
            <option
              key={`${typeof option.value}:${String(option.value)}`}
              value={String(option.value)}
              title={option.description}
            >
              {option.label}{option.count === undefined ? "" : ` (${String(option.count)})`}
            </option>
          ))}
        </select>
      </label>
    );
  } else {
    control = (
      <label className="dp-field" htmlFor={id}>
        <span>{props.label}</span>
        <input
          id={id}
          type={props.control === "date" ? "date" : "text"}
          value={typeof current === "string" ? current : ""}
          placeholder={props.placeholder}
          disabled={props.disabled}
          autoComplete="off"
          onChange={(event) => update(event.currentTarget.value, event.currentTarget.value === "")}
        />
      </label>
    );
  }

  return (
    <div className="dp-page-filter">
      {control}
      {clear}
      {optionState.loading ? <div className="dp-loading">Loading options…</div> : null}
      {props.optionSource && !optionState.loading && !optionState.error && optionState.options.length === 0
        ? <div className="dp-empty">No options available.</div>
        : null}
      {optionState.error ? <div className="dp-error" role="alert">{optionState.error}</div> : null}
      {operationError ? <div className="dp-error" role="alert">{operationError}</div> : null}
    </div>
  );
}

function PageDateRangeFilter({ props }: { props: PageDateRangeFilterProps }) {
  const runtime = useContext(ActionRuntimeContext);
  const startId = useId();
  const endId = useId();
  const [operationError, setOperationError] = useState<string>();
  if (!runtime) return <div className="dp-error" role="alert">Action runtime is unavailable</div>;
  for (const parameter of [props.startParameter, props.endParameter]) {
    const declaration = runtime.searchParameters[parameter];
    if (!declaration) return <div className="dp-error" role="alert">Unknown page parameter {JSON.stringify(parameter)}</div>;
    if (declaration.type !== "string") {
      return <div className="dp-error" role="alert">Page parameter {JSON.stringify(parameter)} must be string</div>;
    }
  }
  const search = runtime.context.search as Record<string, unknown> | undefined;
  const history = props.history ?? "push";

  function update(parameter: string, value: string) {
    setOperationError(undefined);
    void runtime!.dispatch({
      type: "updateSearch",
      ...(value === "" ? { remove: [parameter] } : { set: { [parameter]: value } }),
      history,
    }).catch((reason: unknown) => {
      setOperationError(reason instanceof Error ? reason.message : String(reason));
    });
  }

  return (
    <fieldset className="dp-page-filter dp-date-range" disabled={props.disabled}>
      <legend>{props.label}</legend>
      <label className="dp-field" htmlFor={startId}>
        <span>{props.label} from</span>
        <input
          id={startId}
          type="date"
          value={typeof search?.[props.startParameter] === "string" ? String(search[props.startParameter]) : ""}
          onChange={(event) => update(props.startParameter, event.currentTarget.value)}
        />
      </label>
      <label className="dp-field" htmlFor={endId}>
        <span>{props.label} to</span>
        <input
          id={endId}
          type="date"
          value={typeof search?.[props.endParameter] === "string" ? String(search[props.endParameter]) : ""}
          onChange={(event) => update(props.endParameter, event.currentTarget.value)}
        />
      </label>
      {props.clearable ? (
        <button
          type="button"
          className="dp-filter-clear"
          aria-label={`Clear ${props.label}`}
          onClick={() => {
            setOperationError(undefined);
            void runtime.dispatch({
              type: "updateSearch",
              remove: [props.startParameter, props.endParameter],
              history,
            }).catch((reason: unknown) => {
              setOperationError(reason instanceof Error ? reason.message : String(reason));
            });
          }}
        >
          Clear
        </button>
      ) : null}
      {operationError ? <div className="dp-error" role="alert">{operationError}</div> : null}
    </fieldset>
  );
}

function ForEach({
  props,
  children,
}: PropsWithChildren<{ props: ForEachProps }>) {
  const parentRuntime = useContext(ActionRuntimeContext);
  const items = resolveValueExpression(props.items, parentRuntime?.context ?? {});
  if (!Array.isArray(items)) {
    return <div className="dp-error" role="alert">ForEach items must resolve to an array</div>;
  }

  const filters = (props.filters ?? []).map((filter) => ({
    ...filter,
    value: resolveValueExpression(filter.value, parentRuntime?.context ?? {}),
  })).filter(({ value }) => value !== "" && value !== null && value !== undefined);
  const periodFilter = props.calendarFilter;
  const search = parentRuntime?.context.search as Record<string, unknown> | undefined;
  const range = periodFilter && calendarPeriod(search?.[periodFilter.parameter]);
  const filtered = filters.length === 0 && !range ? items : items.filter((item) => {
    if (range && periodFilter && !containsCalendarDay(range, readResultPath(item, [periodFilter.field]))) return false;
    return filters.every((filter) => {
      const actual = readResultPath(item, [filter.field]);
      if (filter.match === "includes") return Array.isArray(actual) && actual.includes(filter.value);
      return filter.match === "notEquals" ? actual !== filter.value : actual === filter.value;
    });
  });
  const usedKeys = new Set<string>();
  return <>{filtered.map((item, index) => {
    let key = `index:${index}`;
    if (props.itemKey) {
      const candidate = readResultPath(item, props.itemKey);
      const trackedKey = ["string", "number", "boolean"].includes(typeof candidate)
        ? `track:${String(candidate)}`
        : undefined;
      if (trackedKey && !usedKeys.has(trackedKey)) {
        key = trackedKey;
        usedKeys.add(trackedKey);
      } else if (trackedKey) {
        console.warn(
          `ForEach itemKey ${props.itemKey.join(".")} resolved a duplicate key at index ${index}; falling back to the array index.`,
        );
      } else {
        console.warn(
          `ForEach itemKey ${props.itemKey.join(".")} did not resolve to a scalar at index ${index}; falling back to the array index.`,
        );
      }
    }
    const localContext: ActionContext = {
      [props.as]: item,
      ...(props.indexAs ? { [props.indexAs]: index } : {}),
    };
    const runtime: ActionRuntimeValue = {
      context: { ...(parentRuntime?.context ?? {}), ...localContext },
      searchParameters: parentRuntime?.searchParameters ?? {},
      dispatch(action, actionContext = {}) {
        if (!parentRuntime) {
          return Promise.reject(new Error("Action runtime is unavailable"));
        }
        return parentRuntime.dispatch(action, { ...localContext, ...actionContext });
      },
    };
    return <ActionRuntimeContext.Provider key={key} value={runtime}>{children}</ActionRuntimeContext.Provider>;
  })}</>;
}

function useGraphqlRows(data: GraphqlDataSource, query: CompiledQuery | undefined) {
  const resolved = useGraphqlVariables(data);
  const requestedRevision = useQueryRefresh(query?.id);
  const [rows, setRows] = useState<Array<Record<string, unknown>>>();
  const [error, setError] = useState<string>();
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((current) => current + 1), []);

  useEffect(() => {
    if (!query) return;
    const abortController = new AbortController();
    setRows(undefined);
    setError(undefined);

    if (resolved.error) {
      setError(resolved.error);
      return;
    }

    async function load() {
      const response = await fetch(data.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: query!.document, variables: resolved.variables }),
        signal: abortController.signal,
      });
      if (!response.ok) {
        throw new Error(`GraphQL request failed with status ${response.status}`);
      }
      const payload: unknown = await response.json();
      if (
        typeof payload === "object" &&
        payload !== null &&
        Array.isArray((payload as { errors?: unknown }).errors)
      ) {
        const firstError = (payload as { errors: Array<{ message?: string }> }).errors[0];
        throw new Error(firstError?.message ?? "GraphQL returned an error");
      }
      const result = readResultPath(payload, data.resultPath);
      if (!Array.isArray(result)) {
        throw new Error(
          `GraphQL resultPath did not resolve to an array: ${data.resultPath.join(".")}`,
        );
      }
      if (!abortController.signal.aborted) {
        setRows(result as Array<Record<string, unknown>>);
      }
    }

    load().catch((reason: unknown) => {
      if (!abortController.signal.aborted) {
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    });
    return () => abortController.abort();
  }, [data.endpoint, data.resultPath, query, resolved.identity, revision, requestedRevision]);

  return { rows, error, reload };
}

function VegaVisualization({
  visualization,
  query,
}: {
  visualization: ChartProps & { renderer: "vega" | "vega-lite" };
  query: CompiledQuery;
}) {
  const container = useRef<HTMLDivElement>(null);
  const runtime = useContext(ActionRuntimeContext);
  const clickRuntime = useRef(runtime);
  clickRuntime.current = runtime;
  const [clickError, setClickError] = useState<string>();
  const { rows: queryRows, error } = useGraphqlRows(visualization.data, query);
  const search = runtime?.context.search as Record<string, unknown> | undefined;
  const periodFilter = visualization.calendarFilter;
  const period = periodFilter && search?.[periodFilter.parameter];
  const field = periodFilter?.field;
  const rows = useMemo(() => {
    const range = calendarPeriod(period);
    return range && field
      ? queryRows?.filter((row) => containsCalendarDay(range, readResultPath(row, [field])))
      : queryRows;
  }, [queryRows, period, field]);
  const action = visualization.onMarkClick;

  useEffect(() => {
    if (!container.current || !rows) return;
    let active = true;
    let view: Awaited<ReturnType<typeof embed>>["view"] | undefined;
    container.current.replaceChildren();

    const mode = visualization.renderer === "vega" ? "vega" : "vega-lite";
    const spec = visualization.spec;
    const data = mode === "vega" && Array.isArray(spec.data)
      ? spec.data.map((dataset) => dataset?.name === "source" ? { ...dataset, values: rows } : dataset)
      : { values: rows };
    embed(container.current, { ...spec, data } as VisualizationSpec, {
        mode,
        actions: false,
        renderer: "svg",
    }).then((result) => {
      if (!active) {
        result.view.finalize();
        return;
      }
      view = result.view;
      if (action) view.addEventListener("click", (_event, item) => {
        const drilldown = item?.datum?.drilldown;
        if (!drilldown || !clickRuntime.current) return;
        void clickRuntime.current.dispatch(action, { mark: { drilldown } })
          .catch((reason: unknown) => setClickError(reason instanceof Error ? reason.message : String(reason)));
      });
    });

    return () => {
      active = false;
      view?.finalize();
    };
  }, [rows, visualization.spec, visualization.renderer, action]);

  if (rows?.length === 0) {
    return <EmptyState props={{ message: "No data available for this chart." }} />;
  }

  return (
    <div className="dp-visualization-frame">
      {!rows && !error ? <div className="dp-status">Loading data…</div> : null}
      {error || clickError ? <div className="dp-error" role="alert">{error ?? clickError}</div> : null}
      <div className="dp-visualization" ref={container} />
    </div>
  );
}

type TableBrowserQueryProps =
  | { mode: "discover"; as: string }
  | { mode: "query"; resource?: unknown; table?: unknown; variables?: unknown; as?: string };

const BrowserProvidersContext = createContext<BrowserProvider[] | undefined>(undefined);
const BrowserReadContext = createContext<{ field: string; read: ReadPhysicalRecords; readRowCells?: ReadPhysicalRecords; table?: string } | undefined>(undefined);

function BrowserContextValue({ name, value, children }: PropsWithChildren<{ name: string; value: unknown }>) {
  const parent = useContext(ActionRuntimeContext);
  const localContext = { [name]: value };
  const runtime: ActionRuntimeValue = {
    context: { ...parent?.context, ...localContext },
    searchParameters: parent?.searchParameters ?? {},
    dispatch: (action, context) => parent
      ? parent.dispatch(action, { ...localContext, ...context })
      : Promise.reject(new Error("Action runtime is unavailable")),
  };
  return <ActionRuntimeContext.Provider value={runtime}>{children}</ActionRuntimeContext.Provider>;
}

function BrowserProviders({ children }: { children: (providers: BrowserProvider[]) => ReactNode }) {
  const inherited = useContext(BrowserProvidersContext);
  const identifiers = useContext(GraphqlResourceIdsContext);
  const revision = useQueryRefresh(undefined);
  const request = useMemo(() => ({}), [identifiers, revision]);
  const [settled, setSettled] = useState<{ request: object; providers?: BrowserProvider[]; error?: string }>();
  useEffect(() => {
    if (inherited) return;
    const controller = new AbortController();
    discoverBrowserProviders(controller.signal, "/graphql", identifiers).then(
      providers => {
        if (!controller.signal.aborted) setSettled({ request, providers });
      },
      error => {
        if (!controller.signal.aborted) setSettled({ request, error: error instanceof Error ? error.message : String(error) });
      },
    );
    return () => controller.abort();
  }, [inherited, request]);

  const result = settled?.request === request ? settled : undefined;
  const providers = inherited ?? result?.providers;
  if (providers) return <BrowserProvidersContext.Provider value={providers}>{children(providers)}</BrowserProvidersContext.Provider>;
  if (result?.error) return <div className="dp-error" role="alert">{result.error}</div>;
  return <div className="dp-loading">Loading sources…</div>;
}

function browserQueryInput(props: Extract<TableBrowserQueryProps, { mode: "query" }>, context: ActionContext) {
  const resource = resolveValueExpression(props.resource, context);
  const table = resolveValueExpression(props.table, context);
  const variables = z.record(z.string(), z.unknown()).parse(resolveValueExpression(props.variables ?? {}, context));
  if (resource !== undefined && (typeof resource !== "string" || !resource)) throw new Error("Specify a table source.");
  if (table !== undefined && (typeof table !== "string" || !table)) throw new Error("Specify a table name.");
  if (table !== undefined) {
    const where = z.record(z.string(), z.unknown()).parse(variables.where ?? {});
    variables.where = { ...where, table_name: { _eq: table } };
  }
  return { resource, table, variables: JSON.stringify(variables) };
}

function BrowserRecords({ provider, table, variables, as, loadRecords, children }: PropsWithChildren<{
  provider: BrowserProvider; table?: string; variables: string; as?: string; loadRecords: boolean;
}>) {
  const revision = useQueryRefresh(undefined);
  const read = useMemo<ReadPhysicalRecords>(() => async <Row,>(input: Record<string, unknown>, signal: AbortSignal) => {
    const value = await fetchGraphqlValue("/graphql", provider.document, input, ["data", "records"], signal);
    if (!Array.isArray(value)) throw new Error(`Source ${provider.id} did not return a list.`);
    return value as Row[];
  }, [provider.document, provider.id, revision]);
  const readRowCells = useMemo<ReadPhysicalRecords | undefined>(() => {
    const document = provider.rowCellsDocument;
    if (!document) return undefined;
    return async <Row,>(input: Record<string, unknown>, signal: AbortSignal) => {
      const value = await fetchGraphqlValue("/graphql", document, input, ["data", "records"], signal);
      if (!Array.isArray(value)) throw new Error(`Source ${provider.id} did not return a list.`);
      return value as Row[];
    };
  }, [provider.rowCellsDocument, provider.id, revision]);
  const request = useMemo(() => ({}), [read, variables, loadRecords]);
  const [settled, setSettled] = useState<{ request: object; records?: unknown[]; error?: string }>();
  useEffect(() => {
    if (!loadRecords) return;
    const controller = new AbortController();
    read(JSON.parse(variables), controller.signal).then(
      records => {
        if (!controller.signal.aborted) setSettled({ request, records });
      },
      error => {
        if (!controller.signal.aborted) setSettled({ request, error: error instanceof Error ? error.message : String(error) });
      },
    );
    return () => controller.abort();
  }, [request]);

  const result = settled?.request === request ? settled : undefined;
  if (loadRecords && result?.error) return <div className="dp-error" role="alert">{result.error}</div>;
  if (loadRecords && !result?.records) return <div className="dp-loading">Loading records…</div>;
  return <BrowserReadContext.Provider value={{ field: provider.field, read, readRowCells, table }}>
    {loadRecords && as ? <BrowserContextValue name={as} value={result?.records}>{children}</BrowserContextValue> : children}
  </BrowserReadContext.Provider>;
}

function TableBrowserQuery({ props, children }: PropsWithChildren<{ props: TableBrowserQueryProps }>) {
  const runtime = useContext(ActionRuntimeContext);
  if (props.mode === "discover") return <BrowserProviders>{providers =>
    <BrowserContextValue name={props.as} value={providers}>
      {providers.length === 0 && <div className="dp-empty">No tables are published.</div>}
      {children}
    </BrowserContextValue>
  }</BrowserProviders>;

  let input;
  try {
    input = browserQueryInput(props, runtime?.context ?? {});
  } catch (error) {
    return <div className="dp-error" role="alert">{error instanceof Error ? error.message : String(error)}</div>;
  }
  return <BrowserProviders>{providers => {
    const provider = selectBrowserProvider(providers, input.resource);
    if (!provider) {
      const message = input.resource
        ? `Table source ${input.resource} is unavailable.`
        : providers.length > 0 ? "Choose a table source." : "No table sources are available.";
      return <div className="dp-error" role="alert">{message}</div>;
    }
    return <BrowserRecords provider={provider} table={input.table} variables={input.variables}
      as={props.as} loadRecords={props.as !== undefined || props.variables !== undefined}>
      {children}
    </BrowserRecords>;
  }}</BrowserProviders>;
}

const BrowserCatalogContext = createContext(false);

function TableBrowserCatalog({ children }: PropsWithChildren) {
  const runtime = useContext(ActionRuntimeContext);
  const revision = useQueryRefresh(undefined);
  const [error, setError] = useState<string>();
  const createReader = useCallback((provider: BrowserProvider): ReadPhysicalRecords =>
    async <Row,>(input: Record<string, unknown>, signal: AbortSignal) => {
      const value = await fetchGraphqlValue("/graphql", provider.catalogDocument, input, ["data", "records"], signal);
      if (!Array.isArray(value)) throw new Error(`Source ${provider.id} did not return a list.`);
      return value as Row[];
    }, [revision]);
  if (!runtime) return null;
  const expanded = new Set((runtime.context.search as { browseOpen?: string[] }).browseOpen);
  const dispatch = (action: DeclarativeAction) => {
    setError(undefined);
    void runtime.dispatch(action).catch(reason => setError(reason instanceof Error ? reason.message : String(reason)));
  };
  const actions: CatalogActions = {
    expanded,
    selected: runtime.context.parameters as CatalogActions["selected"],
    toggle: path => {
      const key = JSON.stringify(path);
      const descendants = key.slice(0, -1) + ",";
      const browseOpen = expanded.has(key)
        ? [...expanded].filter(item => item !== key && !item.startsWith(descendants))
        : [...expanded, key];
      dispatch({ type: "updateSearch", set: { browseOpen } });
    },
    openTable: (resource, table) => dispatch(openBrowserTable("browse", table, resource)),
  };
  return <BrowserCatalogContext.Provider value={true}>
    <BrowserProviders>{providers => <>
      <nav className="tb-catalog" aria-label="Table catalog">
        <h2>Table catalog</h2>
        {error && <p role="alert">{error}</p>}
        {providers.length ? <ul>
          {providers.map(provider => <CatalogResource key={provider.field} provider={provider}
            createReader={createReader} actions={actions} />)}
        </ul> : <p>No tables are published.</p>}
      </nav>
      {children}
    </>}</BrowserProviders>
  </BrowserCatalogContext.Provider>;
}

function TableBrowser({ props }: { props: {
  queryPrefix?: string;
  browseRoute?: string;
  tableAliases?: Record<string, string>;
  recordKeyColumns?: Record<string, string>;
} }) {
  const runtime = useContext(ActionRuntimeContext);
  const withCatalog = useContext(BrowserCatalogContext);
  const { queries } = useContext(RuntimeContext);
  const scoped = useContext(BrowserReadContext);
  const queryId = (props.queryPrefix ?? "") + "physical";
  const revision = useQueryRefresh(queryId);
  const query = queries[queryId];
  const read = useMemo(() => async <Row,>(variables: Record<string, unknown>, signal: AbortSignal) => {
    if (!query) throw new Error(`Query ${queryId} is not declared`);
    const value = await fetchGraphqlValue("/graphql", query.document, variables, ["data", "records"], signal);
    if (!Array.isArray(value)) throw new Error(`Query ${queryId} did not return a list`);
    return value as Row[];
  }, [queryId, query, revision]);
  const parameters = runtime?.context.parameters as { table?: string; resource?: string } | undefined;
  const table = scoped?.table ?? parameters?.table;
  const [error, setError] = useState<string>();
  if (typeof table !== "string" || !runtime) return null;
  function dispatch(action: DeclarativeAction) {
    setError(undefined);
    void runtime!.dispatch(action).catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : String(reason));
    });
  }
  return <TableBrowserView
    key={scoped?.field}
    table={table}
    withCatalog={withCatalog}
    search={runtime.context.search as TableBrowserSearch}
    read={scoped?.read ?? read}
    readRowCells={scoped?.readRowCells}
    navigationResource={scoped ? parameters?.resource : undefined}
    browseRoute={props.browseRoute ?? "browse"}
    tableAliases={props.tableAliases}
    recordKeyColumns={props.recordKeyColumns}
    dispatch={dispatch}
    error={error}
  />;
}

function TaskTracker({ props }: { props: ChartProps }) {
  const runtime = useContext(ActionRuntimeContext);
  const { queries } = useContext(RuntimeContext);
  const query = queries[props.data.queryId];
  const { rows, error } = useGraphqlRows(props.data, query);
  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.data.queryId}</div>;
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!rows) return <div className="dp-status">Loading task tracker…</div>;
  if (rows.length === 0) return <EmptyState props={{ message: "No tasks to display." }} />;
  const spec = props.spec as {
    rowHeight?: number;
    initialTaskWidth?: number;
    timelineDayWidth?: number;
  };
  const search = runtime?.context.search as Record<string, unknown> | undefined;
  const interval = ["all", "24h", "7d", "30d"].includes(String(search?.interval))
    ? search?.interval as TaskTrackerInterval
    : "all";
  const taskRecords = rows as unknown as TaskTimelineRecord[];
  const taskUuidByIdentifier = new Map<string, string>();
  const taskIdByUuid = new Map<string, string>();
  for (const record of taskRecords) {
    taskUuidByIdentifier.set(record.uuid, record.uuid);
    taskUuidByIdentifier.set(record.task_id, record.uuid);
    taskIdByUuid.set(record.uuid, record.task_id);
  }
  const selectedTaskIdentifiers = Array.isArray(search?.task)
    ? search.task.filter((value): value is string => typeof value === "string")
    : [];
  const selectedTaskUuids = selectedTaskIdentifiers.map((identifier) => (
    taskUuidByIdentifier.get(identifier) ?? identifier
  ));
  const visibleStatuses = Array.isArray(search?.status)
    ? search.status.filter((value): value is TaskStatus => TASK_STATUSES.includes(value as TaskStatus))
    : [...TASK_STATUSES];
  const detailTaskUuid = typeof search?.detail === "string"
    ? taskUuidByIdentifier.get(search.detail) ?? search.detail
    : null;

  function updateTrackerSearch(set: Record<string, unknown>, remove: string[] = []) {
    if (!runtime) return;
    void runtime.dispatch({ type: "updateSearch", set, remove, history: "push" });
  }

  return (
    <TaskTrackerView
      records={taskRecords}
      rowHeight={spec.rowHeight}
      initialTaskWidth={spec.initialTaskWidth}
      timelineDayWidth={spec.timelineDayWidth}
      interval={interval}
      selectedTaskUuids={selectedTaskUuids}
      visibleStatuses={visibleStatuses}
      detailTaskUuid={detailTaskUuid}
      onIntervalChange={(value) => updateTrackerSearch({ interval: value })}
      onSelectedTaskUuidsChange={(values) => updateTrackerSearch(
        values.length > 0 ? { task: values.map((value) => taskIdByUuid.get(value) ?? value) } : {},
        values.length > 0 ? [] : ["task"],
      )}
      onVisibleStatusesChange={(values) => updateTrackerSearch(
        values.length > 0 ? { status: values } : {},
        values.length > 0 ? [] : ["status"],
      )}
      onDetailTaskUuidChange={(value) => updateTrackerSearch(
        value ? { detail: taskIdByUuid.get(value) ?? value } : {},
        value ? [] : ["detail"],
      )}
    />
  );
}

function formatCell(value: unknown, format: TableProps["columns"][number]["format"]) {
  if (value === null || value === undefined) return "—";
  if (format === "datetime") return new Date(String(value)).toLocaleString();
  if (format === "number" && typeof value === "number") return value.toLocaleString();
  if (format === "link") {
    const href = String(value);
    return <a href={href} target="_blank" rel="noreferrer">Open</a>;
  }
  return String(value);
}

const CompactTableContext = createContext(false);

function Table({ props, children }: PropsWithChildren<{ props: { density?: "compact" } }>) {
  const compact = props.density === "compact";
  return <div className="dp-table-scroll">
    <table className={compact ? "dp-table dp-table-compact" : "dp-table"}>
      <CompactTableContext.Provider value={compact}>{children}</CompactTableContext.Provider>
    </table>
  </div>;
}
function TableHead({ children }: PropsWithChildren) { return <thead>{children}</thead>; }
function TableBody({ children }: PropsWithChildren) { return <tbody>{children}</tbody>; }
function TableRow({ props, children }: PropsWithChildren<{ props: { selected?: unknown } }>) {
  const runtime = useContext(ActionRuntimeContext);
  const selected = resolveValueExpression(props.selected, runtime?.context ?? {});
  return <tr data-selected={selected === true ? true : undefined} aria-current={selected === true ? true : undefined}>{children}</tr>;
}
function TableHeader({ props, children }: PropsWithChildren<{ props: { sort?: unknown } }>) {
  const runtime = useContext(ActionRuntimeContext);
  const sort = resolveValueExpression(props.sort, runtime?.context ?? {});
  if (sort !== undefined && !["none", "ascending", "descending", "other"].includes(String(sort))) throw new Error("Invalid TableHeader sort");
  return <th scope="col" aria-sort={sort as "none" | "ascending" | "descending" | "other" | undefined}>{children}</th>;
}
function useControlAction() {
  const runtime = useContext(ActionRuntimeContext);
  const [error, setError] = useState<string>();
  const dispatch = (action: DeclarativeAction) => {
    setError(undefined);
    if (!runtime) {
      setError("Action runtime is unavailable");
      return;
    }
    void runtime.dispatch(action).catch((reason: unknown) => setError(String(reason)));
  };
  return { context: runtime?.context ?? {}, dispatch, error };
}

function TableCell({ props, children }: PropsWithChildren<{ props: {
  value?: unknown;
  format?: TableProps["columns"][number]["format"];
  action?: DeclarativeAction;
  actionLabel?: unknown;
  actionHint?: string;
  expanded?: unknown;
  selected?: unknown;
  focusKey?: unknown;
} }>) {
  const { context, dispatch, error } = useControlAction();
  const compact = useContext(CompactTableContext);
  const value = resolveValueExpression(props.value, context);
  const selected = resolveValueExpression(props.selected, context) === true;
  if (!props.action) {
    const formatted = formatCell(value, props.format);
    return <td data-selected={selected || undefined} title={compact && typeof formatted === "string" && props.value !== undefined ? formatted : undefined}>
      {props.value !== undefined ? formatted : children}
    </td>;
  }
  const action = props.action;
  const expanded = resolveValueExpression(props.expanded, context);
  const formatted = formatCell(value, props.format === "link" ? "text" : props.format);
  const label = resolveValueExpression(props.actionLabel, context);
  const focusKey = resolveValueExpression(props.focusKey, context);
  const accessibleName = props.actionHint
    ? [props.actionHint, label, formatted].filter(part => part != null && part !== "").join(" ")
    : typeof label === "string" ? label : undefined;
  return <td data-selected={selected || undefined}>
    <button
      type="button"
      className="dp-cell-action"
      aria-label={accessibleName}
      aria-expanded={typeof expanded === "boolean" ? expanded : undefined}
      data-focus-key={focusKey === undefined ? undefined : JSON.stringify(focusKey)}
      title={compact && typeof formatted === "string" ? formatted : undefined}
      onClick={(event) => {
        lastCellTrigger.set(event.currentTarget.ownerDocument, event.currentTarget);
        dispatch(action);
      }}
    >
      {props.value !== undefined ? <span className="dp-cell-action-value">{formatted}</span> : children}
      {typeof expanded === "boolean" ? <span className="dp-disclosure-indicator" aria-hidden="true">⌄</span> : null}
    </button>
    {props.value !== undefined ? children : null}
    {error ? <span role="alert">{error}</span> : null}
  </td>;
}

function ActionButton({ props }: { props: { label: string; action: DeclarativeAction; pressed?: unknown; disabled?: unknown } }) {
  const { context, dispatch, error } = useControlAction();
  const pressed = resolveValueExpression(props.pressed, context);
  const disabled = resolveValueExpression(props.disabled, context) === true;
  return <>
    <button
      type="button"
      aria-pressed={typeof pressed === "boolean" ? pressed : undefined}
      disabled={disabled}
      onClick={() => dispatch(props.action)}
    >{props.label}</button>
    {error ? <span role="alert">{error}</span> : null}
  </>;
}

function Toolbar({ props, children }: PropsWithChildren<{ props: { label?: string } }>) {
  return <div className="dp-toolbar" role={props.label ? "group" : undefined} aria-label={props.label}>{children}</div>;
}

function ActionGroup({ props, children }: PropsWithChildren<{ props: { label: string } }>) {
  return <div className="dp-action-group" role="group" aria-label={props.label}>{children}</div>;
}

const interactiveDescendantSelector = [
  "a[href]",
  "button",
  "input",
  "select",
  "textarea",
  "summary",
  "[contenteditable]:not([contenteditable='false'])",
  "[role='button']",
  "[role='link']",
  "[role='checkbox']",
  "[role='menuitem']",
  "[role='option']",
  "[role='radio']",
  "[role='switch']",
  "[role='tab']",
].join(",");

function comesFromInteractiveDescendant(
  target: EventTarget | null,
  currentTarget: HTMLElement,
): boolean {
  return target instanceof Element
    && target !== currentTarget
    && target.closest(interactiveDescendantSelector) !== null;
}

function DataTable({ props }: { props: TableProps }) {
  const { queries } = useContext(RuntimeContext);
  const actionRuntime = useContext(ActionRuntimeContext);
  const [actionError, setActionError] = useState<string>();
  const [openActionsRow, setOpenActionsRow] = useState<number | null>(null);
  const query = queries[props.queryId];
  const { rows, error } = useGraphqlRows(props, query);

  async function activateRow(row: Record<string, unknown>, rowIndex: number) {
    setActionError(undefined);
    try {
      if (!actionRuntime) throw new Error("Action runtime is unavailable");
      if (props.rowSelection) {
        const value = row[props.rowSelection.valueField];
        if (typeof value !== "string" && typeof value !== "number" && typeof value !== "boolean") {
          throw new Error(`Row selection field ${JSON.stringify(props.rowSelection.valueField)} must be scalar`);
        }
        await actionRuntime.dispatch({
          type: "updateSearch",
          set: { [props.rowSelection.parameter]: String(value) },
          history: props.rowSelection.history ?? "push",
        }, { row, rowIndex });
      } else if (props.rowAction) {
        await actionRuntime.dispatch(props.rowAction, { row, rowIndex });
      }
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.queryId}</div>;
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!rows) return <div className="dp-status">Loading data…</div>;
  if (rows.length === 0) return <EmptyState props={{ message: "No rows to display." }} />;
  const selectedValue = props.rowSelection
    ? (actionRuntime?.context.search as Record<string, unknown> | undefined)?.[props.rowSelection.parameter]
    : undefined;
  const rowIsActionable = Boolean(props.rowSelection || props.rowAction);
  return (
    <>
      {actionError ? <div className="dp-error" role="alert">{actionError}</div> : null}
      <div className="dp-table-scroll">
        <table className="dp-table">
          <thead><tr>{props.columns.map((column) => <th key={column.field}>{column.label}</th>)}{props.rowActions ? <th>Actions</th> : null}</tr></thead>
          <tbody>
            {rows.map((row, index) => {
              const isSelected = props.rowSelection
                ? String(row[props.rowSelection.valueField]) === String(selectedValue ?? "")
                : false;
              const rowLabel = String(row[props.columns[0]!.field] ?? index + 1);
              return (
              <tr
                key={String(row.id ?? index)}
                className={`${rowIsActionable ? "dp-table-row-action" : ""}${isSelected ? " is-selected" : ""}`.trim() || undefined}
                tabIndex={rowIsActionable ? 0 : undefined}
                aria-selected={props.rowSelection ? isSelected : undefined}
                aria-description={rowIsActionable
                  ? "Press Enter or Space to select this row"
                  : undefined}
                onClick={rowIsActionable ? (event) => {
                  if (!comesFromInteractiveDescendant(event.target, event.currentTarget)) {
                    void activateRow(row, index);
                  }
                } : undefined}
                onKeyDown={rowIsActionable ? (event) => {
                  if (comesFromInteractiveDescendant(event.target, event.currentTarget)) return;
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    void activateRow(row, index);
                  }
                } : undefined}
              >
                {props.columns.map((column) => <td key={column.field}>{formatCell(row[column.field], column.format)}</td>)}
                {props.rowActions ? (
                  <td className="dp-table-actions">
                    <button
                      type="button"
                      aria-label={`Actions for ${rowLabel}`}
                      aria-haspopup="menu"
                      aria-expanded={openActionsRow === index}
                      onClick={() => setOpenActionsRow(openActionsRow === index ? null : index)}
                    >
                      ⋯
                    </button>
                    {openActionsRow === index ? (
                      <div role="menu" className="dp-table-actions-menu">
                        {props.rowActions.map((item) => (
                          <button
                            key={item.label}
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              setOpenActionsRow(null);
                              setActionError(undefined);
                              void actionRuntime?.dispatch(item.action, { row, rowIndex: index })
                                .catch((reason: unknown) => setActionError(reason instanceof Error ? reason.message : String(reason)));
                            }}
                          >
                            {item.label}
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </td>
                ) : null}
              </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

interface TodoContextValue {
  items: TodoItem[];
  submit: () => void;
  toggle: (id: string) => Promise<void>;
  rename: (id: string, title: string) => Promise<boolean>;
  pending: Set<string>;
}

const TodoContext = createContext<TodoContextValue | undefined>(undefined);

function useTodos() {
  const context = useContext(TodoContext);
  if (!context) throw new Error("Todo components must be children of TodoList");
  return context;
}

function Form({
  props,
  children,
}: PropsWithChildren<{ props: { ariaLabel: string; endpoint: string; onSuccess?: DeclarativeAction; initialValues?: Record<string, unknown> } }>) {
  const todoContext = useContext(TodoContext);
  const actionRuntime = useContext(ActionRuntimeContext);
  const [error, setError] = useState<string>();
  const [submitting, setSubmitting] = useState(false);
  const [uuidNamespace, setUUIDNamespace] = useState(randomUUID);
  const [draft, setDraft] = useState<Record<string, unknown>>(() => resolveValueExpression(props.initialValues ?? {}, actionRuntime?.context ?? {}) as Record<string, unknown>);
  const formRuntime = actionRuntime ? {
    ...actionRuntime,
    context: { ...actionRuntime.context, form: { values: draft } },
    dispatch: (action: DeclarativeAction, local: ActionContext = {}) => actionRuntime.dispatch(action, { form: { values: draft }, ...local }),
  } : undefined;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const groups = [...form.querySelectorAll<HTMLElement>("[data-datapath-field-group]")];
    const controls = [...form.querySelectorAll<FormControl>("input[name], select[name], textarea[name]")];
    const entries = controlEntries(controls);
    const hasFiles = entries.some(([, value]) => value instanceof File);
    let payload: Record<string, FormDataEntryValue> | Record<string, FormDataEntryValue>[];
    try {
      if (groups.some((group) => group.parentElement?.closest("[data-datapath-field-group]"))) {
        throw new Error("Nested FieldGroup components are not supported");
      }
      if (groups.length > 0 && hasFiles) {
        throw new Error("FieldGroup does not support file inputs");
      }
      if (groups.length === 0) {
        payload = Object.fromEntries(entries);
      } else {
        const commonEntries = controlEntries(controls.filter((control) => (
          !control.closest("[data-datapath-field-group]")
        )));
        const commonNames = new Set(commonEntries.map(([name]) => name));
        payload = groups.map((group) => {
          const groupEntries = controlEntries(
            [...group.querySelectorAll<FormControl>("input[name], select[name], textarea[name]")],
          );
          const groupNames = new Set(groupEntries.map(([name]) => name));
          const collision = [...groupNames].find((name) => commonNames.has(name));
          if (collision) throw new Error(`FieldGroup field \"${collision}\" conflicts with a common form field`);
          return Object.fromEntries([...commonEntries, ...groupEntries]);
        });
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      return;
    }
    const submissionData = new FormData();
    for (const [name, value] of entries) submissionData.append(name, value);
    setError(undefined);
    setSubmitting(true);
    try {
      const response = await fetch(props.endpoint, {
        method: "POST",
        headers: hasFiles ? undefined : { "Content-Type": "application/json" },
        body: hasFiles ? submissionData : JSON.stringify(payload),
      });
      const responsePayload: unknown = await response.json();
      if (!response.ok) {
        const message = typeof responsePayload === "object" && responsePayload !== null
          && "error" in responsePayload ? String(responsePayload.error) : `Form request failed with status ${response.status}`;
        throw new Error(message);
      }
      if (typeof responsePayload !== "object" || responsePayload === null
        || (groups.length > 0 && !Array.isArray(responsePayload))) {
        throw new Error(groups.length > 0 ? "Grouped form response must be a JSON array" : "Form response must contain a saved entity or destination results");
      }
      todoContext?.submit();
      if (props.onSuccess) {
        if (!actionRuntime) throw new Error("Action runtime is unavailable");
        await formRuntime!.dispatch(props.onSuccess, { response: responsePayload });
      }
      form.reset();
      setDraft(resolveValueExpression(props.initialValues ?? {}, actionRuntime?.context ?? {}) as Record<string, unknown>);
      setUUIDNamespace(randomUUID());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ActionRuntimeContext.Provider value={formRuntime}>
    <FormUUIDContext.Provider value={uuidNamespace}>
      <form className="dp-form" aria-label={props.ariaLabel} onSubmit={handleSubmit} aria-busy={submitting}
        onChange={(event) => {
          const values = Object.fromEntries(controlEntries([...event.currentTarget.querySelectorAll<FormControl>("input[name], select[name], textarea[name]")]));
          setDraft((previous) => ({ ...previous, ...values }));
        }}>
        <fieldset className="dp-form-fields" disabled={submitting}>{children}</fieldset>
        {error ? <div className="dp-error" role="alert">{error}</div> : null}
      </form>
    </FormUUIDContext.Provider>
    </ActionRuntimeContext.Provider>
  );
}

function Details({ props, children }: PropsWithChildren<{ props: { label: string; open?: unknown; onToggle?: DeclarativeAction } }>) {
  const { context, dispatch, error } = useControlAction();
  const open = resolveValueExpression(props.open, context);
  return <details open={typeof open === "boolean" ? open : undefined}>
    <summary onClick={(event) => {
      if (!props.onToggle) return;
      if (typeof open === "boolean") event.preventDefault();
      dispatch(props.onToggle);
    }}>{props.label}</summary>
    {children}
    {error ? <span role="alert">{error}</span> : null}
  </details>;
}

type SelectOption = { value: string; label: string };
const selectOptions = z.array(z.object({ value: z.string(), label: z.string() }));

function SelectInput({ props }: { props: { name: string; label: string; defaultValue?: unknown; options?: SelectOption[]; optionsFrom?: unknown } }) {
  const runtime = useContext(ActionRuntimeContext);
  const context = runtime?.context ?? {};
  const value = resolveValueExpression(props.defaultValue, context);
  const dynamic = props.optionsFrom !== undefined;
  const options = props.options ?? selectOptions.safeParse(resolveValueExpression(props.optionsFrom, context)).data ?? [];
  return (
    <label className="dp-field">
      <span>{props.label}</span>
      <select name={props.name} required={dynamic} defaultValue={value == null ? (dynamic ? "" : undefined) : String(value)}>
        {dynamic && <option value="" disabled>{options.length ? "Select…" : "No options available"}</option>}
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </label>
  );
}

function MatchPreview({ props }: { props: { items: unknown; field: string; matchType: unknown; pattern: unknown; label?: string; scope?: Record<string, unknown> } }) {
  const runtime = useContext(ActionRuntimeContext);
  const values = resolveValueExpression(props, runtime?.context ?? {}) as typeof props;
  if (!Array.isArray(values.items)) return <span role="alert">Preview requires a complete array</span>;
  const pattern = typeof values.pattern === "string" ? values.pattern : "";
  const count = pattern ? values.items.filter((item: Record<string, unknown>) => {
    const value = item[props.field];
    return typeof value === "string" && Object.entries(values.scope ?? {}).every(([key, expected]) => expected === "" || expected == null || item[key] === expected)
      && (values.matchType === "exact" ? value === pattern : values.matchType === "like" ? sqliteLike(value, pattern) : values.matchType === "prefix" && value.startsWith(pattern));
  }).length : 0;
  return <output aria-live="polite">{props.label ?? "Matched transactions"}: {count}</output>;
}

function FieldGroup({ children }: PropsWithChildren) {
  return <div className="dp-field-group" data-datapath-field-group>{children}</div>;
}

function TextInput({
  props,
}: {
  props: { name: string; label: string; placeholder?: string; required?: boolean; defaultValue?: unknown };
}) {
  const runtime = useContext(ActionRuntimeContext);
  const defaultValue = resolveValueExpression(props.defaultValue, runtime?.context ?? {});
  return (
    <label className="dp-field">
      <span>{props.label}</span>
      <input
        type="text"
        name={props.name}
        placeholder={props.placeholder}
        required={props.required}
        defaultValue={defaultValue === null || defaultValue === undefined ? undefined : String(defaultValue)}
        autoComplete="off"
      />
    </label>
  );
}

function HiddenInput({ props }: { props: { name: string; value: unknown } }) {
  const runtime = useContext(ActionRuntimeContext);
  const value = resolveValueExpression(props.value, runtime?.context ?? {});
  return <input type="hidden" name={props.name} value={value === null || value === undefined ? "" : String(value)} />;
}

function UUIDInput({ props }: { props: { name: string; seed: string } }) {
  const namespace = useContext(FormUUIDContext);
  if (!namespace) throw new Error("UUIDInput must be a descendant of Form");
  return <input type="hidden" name={props.name} value={uuidv5(props.seed, namespace)} />;
}

function FileInput({
  props,
}: {
  props: { name: string; label: string; accept?: string; required?: boolean; multiple?: boolean };
}) {
  return (
    <label className="dp-field">
      <span>{props.label}</span>
      <input
        type="file"
        name={props.name}
        accept={props.accept}
        required={props.required}
        multiple={props.multiple}
      />
    </label>
  );
}

function SubmitButton({ props }: { props: { label: string } }) {
  return <button className="dp-submit-button" type="submit">{props.label}</button>;
}

function TodoList({
  props,
  children,
}: PropsWithChildren<{ props: z.infer<typeof todoListPropsSchema> }>) {
  const { queries } = useContext(RuntimeContext);
  const query = queries[props.queryId];
  const { rows, error, reload } = useGraphqlRows(props, query);
  const [mutationError, setMutationError] = useState<string>();
  const [pending, setPending] = useState<Set<string>>(() => new Set());
  const items = (rows ?? []).flatMap<TodoItem>((row) => {
    if (row.deleted === 1 || row.deleted === "1") return [];
    const id = typeof row.uuid === "string" ? row.uuid : undefined;
    const title = typeof row.title === "string" ? row.title.trim() : "";
    if (!id || !title) return [];
    return [{
      id,
      title,
      completed: row.done === 1 || row.done === "1",
    }];
  });

  function submit() {
    reload();
  }

  async function writeAction(id: string, field: "done" | "title", value: string | null) {
    if (pending.has(id)) return false;
    setMutationError(undefined);
    setPending((values) => new Set(values).add(id));
    try {
      const response = await fetch(props.mutationEndpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          type: "todo_action",
          task_uuid: id,
          field,
          value,
        }),
      });
      const responsePayload: unknown = await response.json();
      if (!response.ok) {
        const message = typeof responsePayload === "object" && responsePayload !== null
          && "error" in responsePayload ? String(responsePayload.error) : `Todo update failed with status ${response.status}`;
        throw new Error(message);
      }
      reload();
      return true;
    } catch (reason) {
      setMutationError(reason instanceof Error ? reason.message : String(reason));
      return false;
    } finally {
      setPending((values) => {
        const next = new Set(values);
        next.delete(id);
        return next;
      });
    }
  }

  async function toggleTodo(id: string) {
    const current = items.find((item) => item.id === id);
    if (current) await writeAction(id, "done", current.completed ? null : "1");
  }

  async function renameTodo(id: string, title: string) {
    const normalized = title.trim();
    if (!normalized) return false;
    return writeAction(id, "title", normalized);
  }

  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.queryId}</div>;
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!rows) return <div className="dp-status">Loading todos…</div>;

  return (
    <TodoContext.Provider value={{ items, submit, toggle: toggleTodo, rename: renameTodo, pending }}>
      <div className="dp-todos">
        {mutationError ? <div className="dp-error" role="alert">{mutationError}</div> : null}
        {children}
      </div>
    </TodoContext.Provider>
  );
}

function TodoSummary() {
  const { items } = useTodos();
  const completed = items.filter((item) => item.completed).length;
  return <div className="dp-todo-summary" aria-live="polite">{completed} of {items.length} completed</div>;
}

function TodoItems({ props }: { props: { emptyMessage: string } }) {
  const { items, toggle, rename, pending } = useTodos();
  const [editingId, setEditingId] = useState<string>();
  const [draft, setDraft] = useState("");

  function startEditing(item: TodoItem) {
    setEditingId(item.id);
    setDraft(item.title);
  }

  async function saveRename(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    if (await rename(id, draft)) setEditingId(undefined);
  }

  return (
    <>
      {items.length === 0 ? (
        <EmptyState props={{ message: props.emptyMessage }} />
      ) : (
        <ul className="dp-todo-list">
          {items.map((item) => (
            <li key={item.id} className={item.completed ? "dp-todo-completed" : undefined}>
              {editingId === item.id ? (
                <form className="dp-todo-edit" onSubmit={(event) => void saveRename(event, item.id)}>
                  <input
                    aria-label={`Rename ${item.title}`}
                    autoFocus
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                  />
                  <button type="submit" disabled={!draft.trim() || pending.has(item.id)}>Save</button>
                  <button type="button" disabled={pending.has(item.id)} onClick={() => setEditingId(undefined)}>Cancel</button>
                </form>
              ) : (
                <div className="dp-todo-row">
                  <label>
                    <input
                      type="checkbox"
                      checked={item.completed}
                      disabled={pending.has(item.id)}
                      onChange={() => void toggle(item.id)}
                    />
                    <span>{item.title}</span>
                  </label>
                  <button type="button" disabled={pending.has(item.id)} onClick={() => startEditing(item)}>Edit</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Chart({ props, renderer }: { props: ChartProps; renderer: "vega" | "vega-lite" }) {
  const { queries } = useContext(RuntimeContext);
  const query = queries[props.data.queryId];
  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.data.queryId}</div>;
  return <VegaVisualization visualization={{ ...props, renderer }} query={query} />;
}

function Vega({ props }: { props: ChartProps }) {
  return <Chart props={props} renderer="vega" />;
}

function VegaLite({ props }: { props: ChartProps }) {
  return <Chart props={props} renderer="vega-lite" />;
}

const { registry } = defineRegistry(catalog, {
  components: {
    TwoColumnLayout,
    Sidebar,
    Navigation,
    NavigationGroup,
    NavigationItem,
    Main,
    Card,
    TaskTracker, TableBrowser, TableBrowserCatalog, TableBrowserQuery,
    ResourceWorker: ({ props }) => {
      const { resourceId, workerFormTypes } = useContext(RuntimeContext);
      return <ResourceWorker props={props} resourceId={resourceId} formTypes={workerFormTypes} />;
    },
    Vega,
    VegaLite,
    DataTable,
    Table, TableHead, TableBody, TableRow, TableHeader, TableCell, ActionButton, Toolbar, ActionGroup,
    TodoList,
    Query,
    Text,
    ForEach,
    ActiveFilters,
    PageFilter,
    PageDateRangeFilter,
    Form,
    FieldGroup,
    TextInput,
    Details, SelectInput, MatchPreview,
    FileInput,
    HiddenInput,
    UUIDInput,
    SubmitButton,
    TodoSummary,
    TodoItems,
    EmptyState,
    Outlet,
  },
});

function InterfaceRenderer({
  spec,
  outlet = null,
  resource,
  actionRuntime,
}: {
  spec: Record<string, unknown>;
  outlet?: ReactNode;
  resource: CompiledResource;
  actionRuntime: ActionRuntimeValue;
}) {
  const interfaceSpec = spec as unknown as ComponentProps<typeof Renderer>["spec"];
  return (
    <RuntimeContext.Provider value={{
      resourceId: resource.id,
      queries: resource.queries,
      workerFormTypes: resource.workerFormTypes,
    }}>
      <ActionRuntimeContext.Provider value={actionRuntime}>
        <RouteOutletContext.Provider value={outlet}>
          <Renderer spec={interfaceSpec} registry={registry} />
        </RouteOutletContext.Provider>
      </ActionRuntimeContext.Provider>
    </RuntimeContext.Provider>
  );
}

export interface ProjectResourceContext {
  id: string;
  isDefault: boolean;
  label?: string;
}

export type NavigateResource = (
  resourceId: string,
  internalUrl: string,
  history: "push" | "replace",
) => void;

function createScopedActionRuntime(
  resource: CompiledResource,
  resources: ResourceCatalog,
  projectResources: ProjectResourceContext[],
  tree: ReturnType<typeof composeResourceRoutes>,
  router: RouterAdapter,
  match: RouteMatch,
  search: Readonly<Record<string, unknown>>,
  navigateResource?: NavigateResource,
): ActionRuntimeValue {
  const dispatcher = new ActionDispatcher({
    navigate: createNavigateActionHandler(tree, router, {
      resource,
      resources,
      navigateResource,
    }),
    updateSearch: createUpdateSearchActionHandler(
      router,
      composeSearchParameterDeclarations(match.routes),
    ),
    refreshQueries: (action) => {
      window.dispatchEvent(new CustomEvent(QUERY_REFRESH_EVENT, { detail: { resourceId: resource.id, queryIds: action.queryIds } }));
    },
  });
  const searchDeclarations = composeSearchParameterDeclarations(match.routes);
  const context: ActionContext = {
    route: {
      id: match.routes.at(-1)?.id,
      matches: match.routes.map((route) => route.id),
    },
    parameters: match.parameters,
    search,
    resource: { id: resource.id },
    resources: projectResources.map((entry) => ({
      id: entry.id,
      isCurrent: entry.id === resource.id,
      isDefault: entry.isDefault,
      ...(entry.label ? { label: entry.label } : {}),
    })),
  };
  return {
    context,
    searchParameters: searchDeclarations,
    dispatch(action, localContext = {}) {
      return dispatcher.dispatch(action, { ...context, ...localContext });
    },
  };
}

function renderRouteMatch(
  rootResource: CompiledResource,
  resources: ResourceCatalog,
  projectResources: ProjectResourceContext[],
  tree: ReturnType<typeof composeResourceRoutes>,
  router: RouterAdapter,
  match: RouteMatch,
  search: Readonly<Record<string, unknown>>,
  navigateResource?: NavigateResource,
): ReactNode {
  let outlet: ReactNode = null;
  for (const route of [...match.routes].reverse()) {
    if (!route.interface) continue;
    const runtimeRoute = route as RuntimeRouteNode;
    const resource = resources[runtimeRoute.resourceId] ?? rootResource;
    const spec = resource.interfaces?.[route.interface];
    if (!spec) {
      return (
        <div className="dp-error" role="alert">
          Unknown route interface: {route.interface}
        </div>
      );
    }
    const actionRuntime = createScopedActionRuntime(
      resource,
      resources,
      projectResources,
      tree,
      router,
      match,
      search,
      navigateResource,
    );
    outlet = (
      <InterfaceRenderer
        key={`${runtimeRoute.resourceId}:${route.id}`}
        spec={spec}
        outlet={outlet}
        resource={resource}
        actionRuntime={actionRuntime}
      />
    );
  }
  return outlet;
}

export function ResourceRenderer({
  resource,
  resources: suppliedResources,
  projectResources,
  navigateResource,
  router,
}: {
  resource: CompiledResource;
  resources?: ResourceCatalog;
  projectResources?: ProjectResourceContext[];
  navigateResource?: NavigateResource;
  router?: RouterAdapter;
}) {
  const resources = useMemo<ResourceCatalog>(
    () => suppliedResources ?? { [resource.id]: resource },
    [resource, suppliedResources],
  );
  const activeProjectResources = useMemo(
    () => projectResources ?? [],
    [projectResources],
  );
  const activeRouter = useMemo(
    () => router ?? createBrowserRouterAdapter(window),
    [router],
  );
  const location = useSyncExternalStore(
    activeRouter.subscribe,
    activeRouter.getLocation,
    activeRouter.getLocation,
  );
  const routeTree = useMemo(
    () => resource.routes ? composeResourceRoutes(resource, resources) : undefined,
    [resource, resources],
  );
  const match = useMemo(
    () => routeTree ? matchRouteTree(routeTree, location.pathname) : null,
    [routeTree, location.pathname],
  );
  const search = useMemo(() => {
    if (!match) return {};
    const declarations = composeSearchParameterDeclarations(match.routes);
    return parseSearchParameters(
      declarations,
      new URLSearchParams(location.search),
    ).values;
  }, [match, location.search]);
  const content = useMemo<ReactNode>(() => {
    if (routeTree) {
      return match
        ? renderRouteMatch(
          resource,
          resources,
          activeProjectResources,
          routeTree,
          activeRouter,
          match,
          search,
          navigateResource,
        )
        : <div className="dp-error" role="alert">Route not found: {location.pathname}</div>;
    }
    const legacyTree = { version: 1 as const, root: {
      id: "root",
      resourceId: resource.id,
    } };
    const legacyMatch: RouteMatch = { routes: [legacyTree.root], parameters: {} };
    const actionRuntime = createScopedActionRuntime(
      resource,
      resources,
      activeProjectResources,
      legacyTree,
      activeRouter,
      legacyMatch,
      {},
      navigateResource,
    );
    return <InterfaceRenderer
      spec={resource.interface}
      resource={resource}
      actionRuntime={actionRuntime}
    />;
  }, [
    activeProjectResources,
    activeRouter,
    location.pathname,
    match,
    navigateResource,
    resource,
    resources,
    routeTree,
    search,
  ]);
  return (
    <JSONUIProvider registry={registry}>
      {content}
    </JSONUIProvider>
  );
}
