import { encodeContext } from "./slot-context";
import { createContext, useContext, useMemo, useCallback, useState, useSyncExternalStore, type ReactNode } from "react";

export interface Placement { id: string; name: string; proxy: string; context: string }

export interface SlotReport {
  marker: string;
  state: "pending" | "empty" | "failed" | "ready";
  ids: string[];
}

interface SlotBridge {
  watch(node: HTMLElement, receive: (report: SlotReport) => void): () => void;
  standalone: boolean;
  identify(node: HTMLElement): string;
  snapshot(): readonly Placement[];
  subscribe(listener: () => void): () => void;
  attach(id: string, root: HTMLElement): () => void;
}

declare global {
  interface Window { resourceSlots: SlotBridge }
}

export function ResourcePage({children}: {children: ReactNode}) {
  return window.resourceSlots.standalone ? children : null;
}

const Context = createContext("{}");
type Fields = Record<string, unknown>;

function merge(parent: string, value: Fields) {
  try {
    return JSON.stringify({...JSON.parse(parent), ...JSON.parse(encodeContext(value))});
  } catch {
    // Invalid JSON makes the host reject only this placement, including
    // invalid inherited fields. Never send a partial context.
    return "";
  }
}

const Layout = createContext<readonly string[]>([]);
const Item = createContext("*");

interface SlotProps {
  name: string;
  context?: Fields;
  children?: ReactNode;
  fallback?: ReactNode;
}

export function Slot(props: SlotProps) {
  const parent = useContext(Context);
  const context = Object.hasOwn(props, "context") ? merge(parent, props.context!) : parent;
  if (props.children === undefined && props.fallback === undefined) {
    return <span key={props.name} data-dp-slot={props.name} data-dp-context={context}/>;
  }
  return <DecoratedSlot key={props.name} {...props} context={context}/>;
}

function DecoratedSlot({name, context, children, fallback}: Omit<SlotProps,"context"> & {context:string}) {
  const [report, setReport] = useState<SlotReport>();
  const watch = useCallback((node: HTMLSpanElement | null) => {
    if (node) return window.resourceSlots.watch(node, setReport);
  }, []);
  return <span ref={watch} data-dp-slot={name} data-dp-context={context} data-dp-layout="">
    <Layout.Provider value={report?.ids ?? []}>
      <Item.Provider value="*">
        {report?.ids.length ? children ?? <Slot.Content/> : fallback}
      </Item.Provider>
    </Layout.Provider>
  </span>;
}

Slot.Each = function Each({children}: {children: ReactNode}) {
  return useContext(Layout).map(id => <Item.Provider key={id} value={id}>{children}</Item.Provider>);
};

Slot.Content = function Content() {
  const id = useContext(Item);
  return useContext(Layout).length ? <span key={id} data-dp-content={id}/> : null;
};

Slot.ContextProvide = function ContextProvide({value, children}: {value: Fields; children: ReactNode}) {
  const parent = useContext(Context);
  return <Context.Provider value={merge(parent, value)}>{children}</Context.Provider>;
};

export function useSlotContext(): Fields {
  const context = useContext(Context);
  // An invalid ancestor still disables descendant slots. Do not let a
  // local reader crash unrelated siblings or read partially valid fields.
  return useMemo(() => JSON.parse(context || "{}"), [context]);
}

function Output({id, children}: {id: string; children: ReactNode}) {
  const attach = useCallback((node: HTMLSpanElement | null) => {
    if (node) return window.resourceSlots.attach(id, node);
  }, [id]);
  return <span ref={attach}>{children}</span>;
}

export function SlotProxy({name, children}: {name: string; children: ReactNode}) {
  const {subscribe, snapshot, identify} = window.resourceSlots;
  const [proxy, setProxy] = useState<string>();
  const register = useCallback((node: HTMLSpanElement | null) => {
    if (node) setProxy(identify(node));
  }, [identify]);
  const placements = useSyncExternalStore(subscribe, snapshot);
  return <span key={name} ref={register} data-dp-proxy={name}>
    {placements.filter(p => p.name === name && p.proxy === proxy).map(p =>
      <Context.Provider key={p.id} value={p.context}>
        <Output id={p.id}>{children}</Output>
      </Context.Provider>
    )}
  </span>;
}
