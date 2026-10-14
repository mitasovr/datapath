import {
  Children,
  createContext,
  useContext,
  useEffect,
  useRef,
  type ComponentProps,
  type PropsWithChildren,
  type ReactNode,
} from "react";
import { defineCatalog } from "@json-render/core";
import { defineRegistry, JSONUIProvider, Renderer } from "@json-render/react";
import { schema } from "@json-render/react/schema";
import embed, { type VisualizationSpec } from "vega-embed";
import { z } from "zod";
import type { CompiledResource, CompiledVisualization } from "@datapath/contracts";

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
  },
  actions: {},
});

const VisualizationContext = createContext<Record<string, CompiledVisualization>>({});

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

function VegaVisualization({ visualization }: { visualization: CompiledVisualization }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current) return;
    let active = true;
    let view: Awaited<ReturnType<typeof embed>>["view"] | undefined;

    embed(container.current, visualization.spec as VisualizationSpec, {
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
  }, [visualization]);

  return <div className="dp-visualization" ref={container} />;
}

function Visualization({ props }: { props: { visualizationId: string } }) {
  const visualizations = useContext(VisualizationContext);
  const visualization = visualizations[props.visualizationId];
  if (!visualization) {
    return (
      <div className="dp-error" role="alert">
        Unknown visualization: {props.visualizationId}
      </div>
    );
  }
  return <VegaVisualization visualization={visualization} />;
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
  },
});

export function ResourceRenderer({ resource }: { resource: CompiledResource }) {
  const interfaceSpec = resource.interface as unknown as ComponentProps<typeof Renderer>["spec"];
  return (
    <VisualizationContext.Provider value={resource.visualizations}>
      <JSONUIProvider registry={registry}>
        <Renderer spec={interfaceSpec} registry={registry} />
      </JSONUIProvider>
    </VisualizationContext.Provider>
  );
}
