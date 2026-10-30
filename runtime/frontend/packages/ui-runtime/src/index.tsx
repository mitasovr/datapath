import React, {
  Children,
  createContext,
  type FormEvent,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type PropsWithChildren,
  type ReactNode,
} from "react";
import { defineCatalog } from "@json-render/core";
import { defineRegistry, JSONUIProvider, Renderer } from "@json-render/react";
import { schema } from "@json-render/react/schema";
import embed, { type VisualizationSpec } from "vega-embed";
import { v5 as uuidv5 } from "uuid";
import { z } from "zod";
import { graphqlDataSourceSchema } from "@datapath/contracts";
import type {
  CompiledQuery,
  CompiledResource,
  CompiledVisualization,
  GraphqlDataSource,
} from "@datapath/contracts";
import { TaskTracker, type TaskTimelineRecord } from "./task-tracker.js";

const tablePropsSchema = graphqlDataSourceSchema.extend({
  columns: z.array(
    z.object({
      field: z.string().min(1),
      label: z.string().min(1),
      format: z.enum(["text", "number", "datetime", "link"]).optional(),
    }),
  ).min(1),
});

type TableProps = z.infer<typeof tablePropsSchema>;

const todoListPropsSchema = graphqlDataSourceSchema.extend({
  mutationEndpoint: z.string().min(1),
});

interface TodoItem {
  id: string;
  title: string;
  completed: boolean;
}
type FormPayload = Record<string, unknown>;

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
      }),
      description: "A titled content surface",
    },
    Visualization: {
      props: z.object({
        visualizationId: z.string(),
      }),
      description: "A visualization declared by the current resource",
    },
    DataTable: {
      props: tablePropsSchema,
      description: "A table populated by a declared GraphQL operation",
    },
    TodoList: {
      props: todoListPropsSchema,
      description: "A todo list populated by a declared GraphQL operation",
    },
    Form: {
      props: z.object({
        ariaLabel: z.string(),
        endpoint: z.string().min(1),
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
      }),
      description: "A labelled text input",
    },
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
        value: z.string(),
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
  },
  actions: {},
});

interface RuntimeDeclarations {
  queries: Record<string, CompiledQuery>;
  visualizations: Record<string, CompiledVisualization>;
}

const RuntimeContext = createContext<RuntimeDeclarations>({
  queries: {},
  visualizations: {},
});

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

function NavigationItem({ props }: { props: { label: string; active?: boolean } }) {
  return (
    <div
      className={`dp-navigation-item${props.active ? " dp-navigation-item-active" : ""}`}
      aria-current={props.active ? "page" : undefined}
    >
      {props.label}
    </div>
  );
}

function Main({ children }: PropsWithChildren) {
  return <main className="dp-main">{children}</main>;
}

function Card({ props, children }: PropsWithChildren<{ props: { title: string } }>) {
  return (
    <section className="dp-card">
      <header className="dp-card-header">
        <h1>{props.title}</h1>
      </header>
      <div className="dp-card-body">{children}</div>
    </section>
  );
}

function EmptyState({ props }: { props: { message: string } }) {
  return <div className="dp-empty">{props.message}</div>;
}

function readResultPath(value: unknown, path: string[]): unknown {
  return path.reduce<unknown>((current, segment) => {
    if (typeof current !== "object" || current === null || Array.isArray(current)) {
      return undefined;
    }
    return (current as Record<string, unknown>)[segment];
  }, value);
}

function useGraphqlRows(data: GraphqlDataSource, query: CompiledQuery | undefined) {
  const [rows, setRows] = useState<Array<Record<string, unknown>>>();
  const [error, setError] = useState<string>();
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((current) => current + 1), []);

  useEffect(() => {
    if (!query) return;
    const abortController = new AbortController();
    setRows(undefined);
    setError(undefined);

    async function load() {
      const response = await fetch(data.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: query!.document, variables: data.variables ?? {} }),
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
      setRows(result as Array<Record<string, unknown>>);
    }

    load().catch((reason: unknown) => {
      if (!abortController.signal.aborted) {
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    });
    return () => abortController.abort();
  }, [data, query, revision]);

  return { rows, error, reload };
}

function VegaVisualization({
  visualization,
  query,
}: {
  visualization: CompiledVisualization;
  query: CompiledQuery;
}) {
  const container = useRef<HTMLDivElement>(null);
  const { rows, error } = useGraphqlRows(visualization.data, query);

  useEffect(() => {
    if (!container.current || !rows) return;
    let active = true;
    let view: Awaited<ReturnType<typeof embed>>["view"] | undefined;
    container.current.replaceChildren();

    embed(container.current, {
      ...visualization.spec,
      data: { values: rows },
    } as VisualizationSpec, {
        actions: false,
        renderer: "svg",
    }).then((result) => {
      if (active) view = result.view;
      else result.view.finalize();
    });

    return () => {
      active = false;
      view?.finalize();
    };
  }, [rows, visualization.spec]);

  if (rows?.length === 0) {
    return <EmptyState props={{ message: "No data available for this chart." }} />;
  }

  return (
    <div className="dp-visualization-frame">
      {!rows && !error ? <div className="dp-status">Loading data…</div> : null}
      {error ? <div className="dp-error" role="alert">{error}</div> : null}
      <div className="dp-visualization" ref={container} />
    </div>
  );
}

function TaskTrackerVisualization({
  visualization,
  query,
}: {
  visualization: CompiledVisualization;
  query: CompiledQuery;
}) {
  const { rows, error } = useGraphqlRows(visualization.data, query);
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!rows) return <div className="dp-status">Loading task tracker…</div>;
  if (rows.length === 0) return <EmptyState props={{ message: "No tasks to display." }} />;
  const spec = visualization.spec as {
    rowHeight?: number;
    initialTaskWidth?: number;
    timelineDayWidth?: number;
  };
  return (
    <TaskTracker
      records={rows as unknown as TaskTimelineRecord[]}
      rowHeight={spec.rowHeight}
      initialTaskWidth={spec.initialTaskWidth}
      timelineDayWidth={spec.timelineDayWidth}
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

function DataTable({ props }: { props: TableProps }) {
  const { queries } = useContext(RuntimeContext);
  const query = queries[props.queryId];
  const { rows, error } = useGraphqlRows(props, query);
  if (!query) return <div className="dp-error" role="alert">Unknown query: {props.queryId}</div>;
  if (error) return <div className="dp-error" role="alert">{error}</div>;
  if (!rows) return <div className="dp-status">Loading data…</div>;
  if (rows.length === 0) return <EmptyState props={{ message: "No rows to display." }} />;
  return (
    <div className="dp-table-scroll">
      <table className="dp-table">
        <thead><tr>{props.columns.map((column) => <th key={column.field}>{column.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={String(row.id ?? index)}>
              {props.columns.map((column) => <td key={column.field}>{formatCell(row[column.field], column.format)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface TodoContextValue {
  items: TodoItem[];
  submit: (payload: FormPayload) => void;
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
}: PropsWithChildren<{ props: { ariaLabel: string; endpoint: string } }>) {
  const todoContext = useContext(TodoContext);
  const [error, setError] = useState<string>();
  const [submitting, setSubmitting] = useState(false);
  const [uuidNamespace, setUUIDNamespace] = useState(randomUUID);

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
        || (groups.length === 0 && Array.isArray(responsePayload))
        || (groups.length > 0 && !Array.isArray(responsePayload))) {
        throw new Error(groups.length > 0 ? "Grouped form response must be a JSON array" : "Form response must be a JSON object");
      }
      if (!Array.isArray(responsePayload)) todoContext?.submit(responsePayload as FormPayload);
      form.reset();
      setUUIDNamespace(randomUUID());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <FormUUIDContext.Provider value={uuidNamespace}>
      <form className="dp-form" aria-label={props.ariaLabel} onSubmit={handleSubmit} aria-busy={submitting}>
        <fieldset className="dp-form-fields" disabled={submitting}>{children}</fieldset>
        {error ? <div className="dp-error" role="alert">{error}</div> : null}
      </form>
    </FormUUIDContext.Provider>
  );
}

function FieldGroup({ children }: PropsWithChildren) {
  return <div className="dp-field-group" data-datapath-field-group>{children}</div>;
}

function TextInput({
  props,
}: {
  props: { name: string; label: string; placeholder?: string; required?: boolean };
}) {
  return (
    <label className="dp-field">
      <span>{props.label}</span>
      <input
        type="text"
        name={props.name}
        placeholder={props.placeholder}
        required={props.required}
        autoComplete="off"
      />
    </label>
  );
}

function HiddenInput({ props }: { props: { name: string; value: string } }) {
  return <input type="hidden" name={props.name} value={props.value} />;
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

function Visualization({ props }: { props: { visualizationId: string } }) {
  const { queries, visualizations } = useContext(RuntimeContext);
  const visualization = visualizations[props.visualizationId];
  if (!visualization) {
    return (
      <div className="dp-error" role="alert">
        Unknown visualization: {props.visualizationId}
      </div>
    );
  }
  const query = queries[visualization.data.queryId];
  if (!query) {
    return (
      <div className="dp-error" role="alert">
        Unknown query: {visualization.data.queryId}
      </div>
    );
  }
  return visualization.renderer === "task-tracker"
    ? <TaskTrackerVisualization visualization={visualization} query={query} />
    : <VegaVisualization visualization={visualization} query={query} />;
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
    Visualization,
    DataTable,
    TodoList,
    Form,
    FieldGroup,
    TextInput,
    FileInput,
    HiddenInput,
    UUIDInput,
    SubmitButton,
    TodoSummary,
    TodoItems,
    EmptyState,
  },
});

export function ResourceRenderer({ resource }: { resource: CompiledResource }) {
  const interfaceSpec = resource.interface as unknown as ComponentProps<typeof Renderer>["spec"];
  return (
    <RuntimeContext.Provider
      value={{ queries: resource.queries, visualizations: resource.visualizations }}
    >
      <JSONUIProvider registry={registry}>
        <Renderer spec={interfaceSpec} registry={registry} />
      </JSONUIProvider>
    </RuntimeContext.Provider>
  );
}
