import {
  Children,
  createContext,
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
import { z } from "zod";
import { graphqlDataSourceSchema } from "@datapath/contracts";
import type {
  CompiledQuery,
  CompiledResource,
  CompiledVisualization,
  GraphqlDataSource,
} from "@datapath/contracts";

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

const catalog = defineCatalog(schema, {
  components: {
    TwoColumnLayout: {
      props: z.object({
        sidebarWidth: z.number().int().min(160).max(480),
      }),
      description: "A sidebar and a fluid main content column",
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

function TwoColumnLayout({
  props,
  children,
}: {
  props: { sidebarWidth: number };
  children?: ReactNode;
}) {
  const columns = Children.toArray(children);
  return (
    <div
      className="dp-shell"
      style={{ gridTemplateColumns: `${props.sidebarWidth}px minmax(0, 1fr)` }}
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
  }, [data, query]);

  return { rows, error };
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
  return <VegaVisualization visualization={visualization} query={query} />;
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
