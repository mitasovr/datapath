import { MAX_MUTATION_SIZE } from "./resource-dom-updates";
import { externalLinks } from "./external-links";
import type { resourceLinkURL } from "./resource-location";
import type { ResourceEvent } from "./resource-worker-entry";
import {
  MUTATION_TYPE_INSERT_CHILD,
  MUTATION_TYPE_REMOVE_CHILD,
  MUTATION_TYPE_UPDATE_TEXT,
  MUTATION_TYPE_UPDATE_PROPERTY,
  UPDATE_PROPERTY_TYPE_ATTRIBUTE,
  NODE_TYPE_COMMENT,
  NODE_TYPE_ELEMENT,
  NODE_TYPE_TEXT,
  ROOT_ID,
  type RemoteNodeSerialization,
} from "@remote-dom/core";
import { DOMRemoteReceiver } from "@remote-dom/core/receivers";
import { z } from "zod";

const tags = new Set([
  "a", "article", "aside", "b", "blockquote", "br", "button", "code", "div", "em",
  "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "input", "hr", "i", "li", "main",
  "nav", "ol", "p", "pre", "section", "small", "span", "strong", "table", "tbody",
  "td", "th", "thead", "tr", "ul",
]);
const attributes = ["title", "class", "lang", "dir", "aria-label", "aria-hidden", "role"];
const events = ["input", "change", "click", "dblclick", "mouseenter", "mouseleave", "mouseover", "mouseout",
  "focus", "blur", "focusin", "focusout"];
const svgTags = new Set([
  "svg", "g", "path", "circle", "ellipse", "rect", "line", "polygon", "polyline",
  "text", "tspan", "title", "desc",
]);
const svgLengths = [
  "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "width", "height",
  "stroke-width", "opacity", "fill-opacity", "stroke-opacity", "font-size",
];
const svgAttributes = [
  ...attributes, ...svgLengths, "viewBox", "points", "d", "fill", "stroke", "color",
  "stroke-linecap", "stroke-linejoin", "fill-rule", "transform", "text-anchor",
];
// Keep the context off native elements and out of the attribute allowlist.
const contexts = new WeakMap<object, unknown>();
const markerKeys = ["data-dp-slot", "data-dp-proxy", "data-dp-content"];
const extraAttributes = new Map([
  ["span", [...markerKeys, "data-dp-layout"]],
  ["button", ["type"]],
  ["input", ["data-text", "type", "accept"]],
  ["a", ["href", "data-external", "tabindex"]],
]);
const elements = Object.fromEntries([
  ...Array.from(tags, tag => [
    tag, {attributes: [...attributes, ...(extraAttributes.get(tag) ?? [])], events: {}},
  ]),
  ...Array.from(svgTags, (tag) => [tag, { attributes: svgAttributes, events: {} }]),
]);

function allowedAttribute(tag: string, name: string, value: unknown) {
  if (value !== null && typeof value !== "string") return false;
  if (tag === "input" && name === "data-text") return true;
  if (attributes.includes(name)) return true;
  if (!svgTags.has(tag) || !svgAttributes.includes(name)) return false;
  if (value === null) return true;
  if (svgLengths.includes(name)) return /^[-+]?(?:\d+\.?\d*|\.\d+)(?:px|em|rem|%)?$/.test(value);
  switch (name) {
    case "fill":
    case "stroke":
    case "color":
      return /^(?:#[a-f0-9]{3,4}|#[a-f0-9]{6}|#[a-f0-9]{8}|[a-z]+|(?:rgb|hsl)a?\([0-9.,% +/\-]+\))$/i.test(value);
    case "viewBox":
    case "points":
      return /^[0-9eE.,+\s-]+$/.test(value);
    case "d":
      return /^[MmZzLlHhVvCcSsQqTtAa0-9eE.,+\s-]+$/.test(value);
    case "transform":
      return /^(?:(?:matrix|translate|scale|rotate|skewX|skewY)\([0-9eE.,+\s-]+\)[ ,]*)+$/.test(value);
    default:
      return /^[a-z-]+$/.test(value);
  }
}

const id = z.string().min(1).max(64).refine((value) => value !== ROOT_ID);
const index = z.number().int().nonnegative();
const nodeSchema = z.object({
  id,
  type: z.number(),
  data: z.string().optional(),
  element: z.string().optional(),
  attributes: z.unknown().optional(),
  children: z.array(z.unknown()).optional(),
});

function filterNode(value: unknown, seen: Set<string>, inSVG: boolean, allowFiles: boolean, resolve?: (href: string) => ReturnType<typeof resourceLinkURL>): RemoteNodeSerialization | undefined {
  const parsed = nodeSchema.safeParse(value);
  if (!parsed.success || seen.has(parsed.data.id)) return;
  const node = parsed.data;
  seen.add(node.id);
  if (node.type === NODE_TYPE_TEXT && node.data !== undefined) {
    return { type: NODE_TYPE_TEXT, id: node.id, data: node.data };
  }
  if (node.type !== NODE_TYPE_ELEMENT || !node.element ||
      !(inSVG ? svgTags.has(node.element) : tags.has(node.element) || node.element === "svg")) {
    // Preserve positions used by later insert/remove records without mounting the subtree.
    return { type: NODE_TYPE_COMMENT, id: node.id, data: "" };
  }

  const allowed: Record<string, string> = {};
  if (node.element === "span") {
    const attrs = node.attributes as Record<string, unknown> | undefined;
    for (const key of markerKeys) {
      const name = attrs?.[key];
      if (typeof name === "string") {
        // Only a decorated slot has consumer-owned, filtered light DOM.
        // Proxies, bare slots and content outlets are immutable leaves.
        if (key === "data-dp-slot" && attrs?.["data-dp-layout"] === "") {
          allowed[key] = name;
          allowed["data-dp-layout"] = "";
          break;
        }
        const marker: RemoteNodeSerialization = {type: NODE_TYPE_ELEMENT, id: node.id, element: "span", attributes: {[key]: name}, children: []};
        if (key === "data-dp-slot") contexts.set(marker, attrs?.["data-dp-context"]);
        return marker;
      }
    }
  }
  const svg = svgTags.has(node.element);
  for (const [name, value] of Object.entries(node.attributes ?? {})) {
    const key = svg && name === "viewbox" ? "viewBox" : name;
    if (node.element === "a" && key === "href" && typeof value === "string") {
      const href = resolve?.(value);
      if (typeof href === "string") allowed.href = href;
      else if (href) {
        allowed["data-external"] = href.external;
        allowed.tabindex = "0";
      }
    }
    if (typeof value === "string" && allowedAttribute(node.element, key, value)) allowed[key] = value;
  }
  if (allowFiles && node.element === "input") {
    const attrs = node.attributes as Record<string,unknown> | undefined;
    if (attrs?.type === "file") {
      allowed.type = "file";
      if (typeof attrs.accept === "string" && /^(\.[a-z0-9]+)(,\.[a-z0-9]+)*$/i.test(attrs.accept)) {
        allowed.accept = attrs.accept;
      }
    }
  }
  if (node.element === "button") allowed.type = "button";
  const children: RemoteNodeSerialization[] = [];
  for (const child of node.children ?? []) {
    const filtered = filterNode(child, seen, svg, allowFiles, resolve);
    if (!filtered) return;
    children.push(filtered);
  }
  const result: RemoteNodeSerialization = { type: NODE_TYPE_ELEMENT, id: node.id, element: node.element,
    ...(svg && { namespaceURI: "http://www.w3.org/2000/svg" }),
    attributes: allowed, children };
  if ("data-dp-layout" in allowed) {
    contexts.set(result, (node.attributes as Record<string, unknown>)["data-dp-context"]);
  }
  return result;
}

function isMarker(node: RemoteNodeSerialization | undefined) {
  return node?.type === NODE_TYPE_ELEMENT && node.element === "span" &&
    markerKeys.some(key => node.attributes?.[key] !== undefined);
}

interface Registration {
  close(): void;
  update?(context: unknown): void;
}

export function connectResourceDOM(
  root: HTMLElement,
  dispatch: (event: ResourceEvent) => void,
  resolve?: (href: string) => ReturnType<typeof resourceLinkURL>,
  allowFiles = false,
  register?: (marker: HTMLElement, id: string) => Registration | undefined,
) {
  const disconnectLinks = externalLinks(root);
  const receiver = new DOMRemoteReceiver({ root, elements });
  const attached = new Map<string, RemoteNodeSerialization>();
  const rootChildren: RemoteNodeSerialization[] = [];

  const nodes = new Map<string, Node>([[ROOT_ID, root]]);
  const markers = new Map<string, Registration>();
  const files = new Map<string,{key:string; file:File}>();
  const fields = new Map<string, { input: HTMLInputElement; revision: number }>();

  function applyText(id: string, value: unknown) {
    const field = fields.get(id);
    if (!field || typeof value !== "string") return;
    let reply: unknown;
    try { reply = JSON.parse(value); } catch { return; }
    if (!Array.isArray(reply) || reply[0] !== field.revision || typeof reply[1] !== "string") return;
    if (field.input.value !== reply[1]) field.input.value = reply[1];
  }

  function track(node: RemoteNodeSerialization, insert: boolean, native?: Node) {
    if (insert && native) nodes.set(node.id, native);
    else nodes.delete(node.id);
    if (insert) attached.set(node.id, node);
    else attached.delete(node.id);
    if (node.type === NODE_TYPE_ELEMENT) {
      if (isMarker(node)) {
        if (insert && native instanceof HTMLElement) {
          const registration = register?.(native, node.id);
          if (registration) {
            markers.set(node.id, registration);
            registration.update?.(contexts.get(node));
          }
        } else {
          markers.get(node.id)?.close();
          markers.delete(node.id);
        }
      }
      if (native instanceof HTMLAnchorElement && native.dataset.external && !native.hasAttribute("role")) {
        native.setAttribute("role", "link");
      }
      if (node.element === "input") {
        files.delete(node.id);
        if (insert && native instanceof HTMLInputElement && native.type !== "file") {
          native.autocomplete = "off";
          fields.set(node.id, { input: native, revision: 0 });
          applyText(node.id, node.attributes?.["data-text"]);
        } else fields.delete(node.id);
      }
      node.children.forEach((child, i) => track(child, insert, native?.childNodes[i]));
    }
  }

  function apply(record: unknown) {
    if (!Array.isArray(record)) return;
    const [operation, target, key, value, kind] = record;
    const node = attached.get(target);
    if (isMarker(node)) {
      if (operation === MUTATION_TYPE_UPDATE_PROPERTY && key === "data-dp-context" &&
          (kind === undefined || kind === UPDATE_PROPERTY_TYPE_ATTRIBUTE)) {
        markers.get(target)?.update?.(value === null ? undefined : value);
      }
      if (node?.type !== NODE_TYPE_ELEMENT || node.attributes?.["data-dp-layout"] !== "" ||
          operation === MUTATION_TYPE_UPDATE_PROPERTY) return;
    }
    const children = target === ROOT_ID ? rootChildren :
      node?.type === NODE_TYPE_ELEMENT ? node.children as RemoteNodeSerialization[] : undefined;
    if (operation === "move" && children && index.safeParse(value).success) {
      // Only reorder a known sibling towards the front. DOMRemoteReceiver
      // consults the live childNodes list for subsequent mutations.
      const parent = nodes.get(target);
      const from = children.findIndex(child => child.id === key);
      const native = nodes.get(key);
      if (!parent || !native || from <= value || parent.childNodes[from] !== native) return;
      parent.insertBefore(native, parent.childNodes[value]!);
      children.splice(value, 0, children.splice(from, 1)[0]!);
    } else if (operation === MUTATION_TYPE_INSERT_CHILD && children && index.safeParse(value).success) {
      const seen = new Set<string>();
      const child = filterNode(key, seen, node?.type === NODE_TYPE_ELEMENT && svgTags.has(node.element), allowFiles, resolve);
      if (!child || Array.from(seen).some((id) => attached.has(id))) return;
      receiver.connection.mutate([[operation, target, child, value]]);
      children.splice(value, 0, child);
      track(child, true, nodes.get(target)?.childNodes[value]);
    } else if (operation === MUTATION_TYPE_REMOVE_CHILD && children &&
        index.safeParse(key).success && children[key]) {
      receiver.connection.mutate([[operation, target, key]]);
      track(children[key], false);
      children.splice(key, 1);
    } else if (operation === MUTATION_TYPE_UPDATE_TEXT && node?.type === NODE_TYPE_TEXT &&
        typeof key === "string") {
      receiver.connection.mutate([[operation, target, key]]);
    } else if (operation === MUTATION_TYPE_UPDATE_PROPERTY && node?.type === NODE_TYPE_ELEMENT &&
        typeof key === "string") {
      if (kind === undefined || kind === UPDATE_PROPERTY_TYPE_ATTRIBUTE) {
        const name = key === "viewbox" ? "viewBox" : key;
        if (node.element === "a" && name === "href") {
          const href = typeof value === "string" ? resolve?.(value) : undefined;
          const external = typeof href === "object" ? href.external : null;
          const set = (key: string, value: string | null) =>
            receiver.connection.mutate([[operation, target, key, value, UPDATE_PROPERTY_TYPE_ATTRIBUTE]]);
          set("href", typeof href === "string" ? href : null);
          set("data-external", external);
          set("tabindex", external ? "0" : null);
          if (!node.attributes?.role) set("role", external ? "link" : null);
          return;
        }
        if (node.element === "input" && name === "data-text") {
          applyText(target, value);
          return;
        }
        if (node.element === "a" && name === "role" && allowedAttribute(node.element, name, value)) {
          attached.set(target, { ...node, attributes: { ...node.attributes, role: value } });
          const anchor = nodes.get(target);
          const role = value ?? (anchor instanceof HTMLAnchorElement && anchor.dataset.external ? "link" : null);
          receiver.connection.mutate([[operation, target, name, role, UPDATE_PROPERTY_TYPE_ATTRIBUTE]]);
          return;
        }
        if (allowedAttribute(node.element, name, value)) {
          receiver.connection.mutate([[operation, target, name, value, UPDATE_PROPERTY_TYPE_ATTRIBUTE]]);
        }
      }
    }
  }

  function update(message: unknown) {
    if (!Array.isArray(message) || JSON.stringify(message).length > MAX_MUTATION_SIZE) {
      throw new Error("Invalid remote DOM batch");
    }
    for (const record of message) apply(record);
  }

  // Resolve the target in the filtered tree before crossing the Worker boundary.
  function forward(event: Event) {
    // A composed event is retargeted to the enclosing placement in capture.
    if (event.composedPath()[0] !== event.target) return;
    let current = event.target as Node | null;
    const path: number[] = [];
    while (current && current !== root) {
      const parent: ParentNode | null = current.parentNode;
      if (!parent) return;
      path.push(Array.prototype.indexOf.call(parent.childNodes, current));
      current = parent;
    }
    let children: readonly RemoteNodeSerialization[] = rootChildren;
    let target: RemoteNodeSerialization | undefined;
    for (const index of path.reverse()) {
      target = children[index];
      if (target?.type !== NODE_TYPE_ELEMENT) return;
      children = target.children;
    }
    if (!target) return;
    let selection;
    if (event.type === "change") {
      if (!(current === root && event.target instanceof HTMLInputElement && event.target.type === "file"
          && nodes.get(target.id) === event.target && allowFiles)) return;
      files.delete(target.id);
      const file = event.target.files?.[0];
      if (file) {
        selection = {key: crypto.randomUUID(), name:file.name};
        files.set(target.id,{key:selection.key,file});
      }
    }
    const field = event.type === "input" ? fields.get(target.id) : undefined;
    if (event.type === "input" && (!field || event.target !== field.input)) return;
    dispatch({
      ...(selection && {selection}),
      ...(field && { value: field.input.value, revision: ++field.revision }),
      id: target.id,
      path,
      type: event.type,
      bubbles: event.bubbles,
      cancelable: event.cancelable,
      detail: event instanceof UIEvent ? event.detail : 0,
    });
  }
  for (const type of events) root.addEventListener(type, forward, true);

  function close() {
    for (const type of events) root.removeEventListener(type, forward, true);
    disconnectLinks();
    for (const registration of markers.values()) registration.close();
    markers.clear();
    receiver.disconnect();
    root.replaceChildren();
    attached.clear();
    nodes.clear();
    files.clear();
    fields.clear();
    rootChildren.length = 0;
  }

  function file(key:string) {
    for (const [id,selected] of files) {
      const input = nodes.get(id);
      if (selected.key === key && input instanceof HTMLInputElement && input.files?.[0] === selected.file) {
        return selected.file;
      }
    }
  }
  return { receiver, update, close, file };
}
