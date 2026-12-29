import {
  MUTATION_TYPE_INSERT_CHILD as INSERT, MUTATION_TYPE_REMOVE_CHILD as REMOVE,
  MUTATION_TYPE_UPDATE_PROPERTY as PROPERTY, MUTATION_TYPE_UPDATE_TEXT as TEXT,
  NODE_TYPE_ELEMENT, ROOT_ID, type RemoteMutationRecord,
} from "@remote-dom/core";

export const MAX_MUTATION_SIZE = 100_000;

// A move retains an already filtered sibling and its placement receivers.
// It is atomic even when a large render is split into multiple batches.
export type ResourceMutation = RemoteMutationRecord | ["move", string, string, number];

type Elements = typeof import("@remote-dom/core/elements");

// Keep the host's per-message limit. Split oversized subtree insertions at
// element boundaries, preserving preorder so parents exist before children.
function sendBatches(records: ResourceMutation[], send: (batch: ResourceMutation[]) => void) {
  let batch: ResourceMutation[] = [];
  let size = 2;
  function add(record: ResourceMutation): void {
    const length = JSON.stringify(record).length + 1;
    if (length + 2 > MAX_MUTATION_SIZE && record[0] === INSERT) {
      const [,parent,node,position] = record;
      if (node.type === NODE_TYPE_ELEMENT && node.children.length) {
        add([INSERT,parent,{...node,children:[]},position]);
        node.children.forEach((child,index) => add([INSERT,node.id,child,index]));
        return;
      }
    }
    // Never let one oversized context invalidate unrelated placements.
    if (length + 2 > MAX_MUTATION_SIZE) {
      if (record[0] === PROPERTY && record[2] === "data-dp-context" && record[3]) {
        return add([PROPERTY, record[1], record[2], ""]);
      }
      if (record[0] === INSERT && record[2].type === NODE_TYPE_ELEMENT &&
          record[2].attributes?.["data-dp-context"]) {
        const node = record[2];
        return add([INSERT, record[1], {...node, attributes:{...node.attributes,"data-dp-context":""}}, record[3]]);
      }
    }
    if (batch.length && size + length > MAX_MUTATION_SIZE) {
      send(batch);
      batch = [];
      size = 2;
    }
    size += length;
    batch.push(record);
  }
  records.forEach(add);
  if (batch.length) send(batch);
}

// Happy DOM omits previousSibling in childList records. Reconcile the final
// order of affected parents against the last tree sent to the host.
export function observeBody(body: Node, Observer: typeof MutationObserver,
  {remoteId,setRemoteId,serializeRemoteNode}: Elements, send: (batch:ResourceMutation[])=>void) {
  const previous = new WeakMap<Node,Node[]>();
  setRemoteId(body,ROOT_ID);
  previous.set(body,[]);

  function remember(node:Node) {
    if (node.nodeType !== NODE_TYPE_ELEMENT) return;
    const children = Array.from(node.childNodes);
    previous.set(node,children);
    children.forEach(remember);
  }

  // Proxy output has its own receiver. Keep its mutations out of the
  // enclosing page (or placement) while retaining the registration marker.
  function visible(target: Node) {
    if (!body.contains(target)) return false;
    const element = target.nodeType === NODE_TYPE_ELEMENT ? target as Element : target.parentElement;
    const proxy = element?.closest("span[data-dp-proxy]");
    return !proxy || !body.contains(proxy);
  }

  function flush(changes:MutationRecord[], parents = new Set<Node>()) {
    const records:ResourceMutation[] = [];
    for (const change of changes) {
      if (change.type === "childList" && visible(change.target)) parents.add(change.target);
    }
    // Remove before inserting, including when a node moves between parents.
    for (const parent of parents) {
      const old = previous.get(parent);
      if (!old) continue;
      for (let i=old.length-1;i>=0;i--) {
        if (old[i]!.parentNode !== parent) {
          records.push([REMOVE,remoteId(parent),i]);
          old.splice(i,1);
        }
      }
    }
    for (const parent of parents) {
      const old = previous.get(parent);
      if (!old) continue; // serialized together with its new ancestor
      Array.from(parent.childNodes).forEach((node,i) => {
        if (old[i] === node) return;
        const from = old.indexOf(node,i);
        if (from !== -1) {
          records.push(["move",remoteId(parent),remoteId(node),i]);
          old.splice(from,1);
          old.splice(i,0,node);
          return;
        }
        old.splice(i,0,node);
        remember(node);
        records.push([INSERT,remoteId(parent),serializeRemoteNode(node),i]);
      });
    }
    for (const {target,type,attributeName} of changes) {
      if (!visible(target)) continue;
      if (type === "characterData") records.push([TEXT,remoteId(target),target.textContent ?? ""]);
      if (type === "attributes" && attributeName && target.nodeType === NODE_TYPE_ELEMENT) {
        records.push([PROPERTY,remoteId(target),attributeName,(target as Element).getAttribute(attributeName)]);
      }
    }
    sendBatches(records,send);
  }

  flush([],new Set([body]));
  const observer = new Observer(records => flush(records));
  observer.observe(body,{
    subtree:true,childList:true,attributes:true,characterData:true,
  });
  return () => observer.disconnect();
}
