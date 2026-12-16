import {
  MUTATION_TYPE_INSERT_CHILD as INSERT, MUTATION_TYPE_REMOVE_CHILD as REMOVE,
  MUTATION_TYPE_UPDATE_PROPERTY as PROPERTY, MUTATION_TYPE_UPDATE_TEXT as TEXT,
  NODE_TYPE_ELEMENT, ROOT_ID, type RemoteMutationRecord,
} from "@remote-dom/core";

type Elements = typeof import("@remote-dom/core/elements");

// Keep the host's per-message limit. Split oversized subtree insertions at
// element boundaries, preserving preorder so parents exist before children.
function sendBatches(records: RemoteMutationRecord[], send: (batch: RemoteMutationRecord[]) => void) {
  let batch: RemoteMutationRecord[] = [];
  let size = 2;
  function add(record: RemoteMutationRecord) {
    const length = JSON.stringify(record).length + 1;
    if (length + 2 > 100_000 && record[0] === INSERT) {
      const [,parent,node,position] = record;
      if (node.type === NODE_TYPE_ELEMENT && node.children.length) {
        add([INSERT,parent,{...node,children:[]},position]);
        node.children.forEach((child,index) => add([INSERT,node.id,child,index]));
        return;
      }
    }
    if (batch.length && size + length > 100_000) {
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
  {remoteId,setRemoteId,serializeRemoteNode}: Elements, send: (batch:RemoteMutationRecord[])=>void) {
  const previous = new WeakMap<Node,Node[]>();
  setRemoteId(body,ROOT_ID);
  previous.set(body,[]);

  function remember(node:Node) {
    if (node.nodeType !== NODE_TYPE_ELEMENT) return;
    const children = Array.from(node.childNodes);
    previous.set(node,children);
    children.forEach(remember);
  }

  function flush(changes:MutationRecord[], parents = new Set<Node>()) {
    const records:RemoteMutationRecord[] = [];
    for (const change of changes) {
      if (change.type === "childList" && body.contains(change.target)) parents.add(change.target);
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
          records.push([REMOVE,remoteId(parent),from]);
          old.splice(from,1);
        }
        old.splice(i,0,node);
        remember(node);
        records.push([INSERT,remoteId(parent),serializeRemoteNode(node),i]);
      });
    }
    for (const {target,type,attributeName} of changes) {
      if (!body.contains(target)) continue;
      if (type === "characterData") records.push([TEXT,remoteId(target),target.textContent ?? ""]);
      if (type === "attributes" && attributeName && target.nodeType === NODE_TYPE_ELEMENT) {
        records.push([PROPERTY,remoteId(target),attributeName,(target as Element).getAttribute(attributeName)]);
      }
    }
    sendBatches(records,send);
  }

  flush([],new Set([body]));
  new Observer(records => flush(records)).observe(body,{
    subtree:true,childList:true,attributes:true,characterData:true,
  });
}
