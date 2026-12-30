import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {ResourcePage, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots";
import query from "../graphql/items.graphql";
import styles from "./basket.module.css";

function Bag() {
  return <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 8H20L21 21H3ZM8 10V7A4 4 0 0 1 16 7V10" fill="none" stroke="currentColor" strokeWidth="2"/>
  </svg>;
}

function Progress({pending, failed}) {
  return <>
    {Boolean(pending) && <span role="status">Updating…</span>}
    {failed && <span role="alert">Could not update {failed}. Check the basket before trying again.</span>}
  </>;
}

function AddToBasket({items, submit, retry, requests}) {
  const {productId, productName} = useSlotContext();
  const [quantity, setQuantity] = useState(1);
  if (typeof productId !== "string" || !productId) return null;
  if (!items) return retry ?? <span>Loading basket…</span>;
  const label = typeof productName === "string" ? "Add " + productName + " to basket" : "Add to basket";
  function add() {
    const name = typeof productName === "string" && productName ? productName : productId;
    submit({product_id:productId, product_name:name}, "add", quantity);
  }
  return <div className={styles.actions}>
    <button type="button" aria-label={label} onClick={add}>
      <Bag/>Add to basket
    </button>
    <div>
      <button type="button" aria-label="Decrease quantity" onClick={() => setQuantity(n => Math.max(1,n-1))}>−</button>
      <span aria-label="Quantity">{quantity}</span>
      <button type="button" aria-label="Increase quantity" onClick={() => setQuantity(n => Math.min(999,n+1))}>+</button>
    </div>
    <strong role="status">In basket: {items.get(productId)?.quantity ?? 0}</strong>
    <Progress {...requests.get(productId)}/>
    {retry}
  </div>;
}

function BasketCount({count, linked = false}) {
  const {href} = useSlotContext();
  const label = "Basket: " + count;
  const counter = <strong className={styles.counter} role="status"><Bag/>{label}</strong>;
  if (!linked || typeof href !== "string" || !href) return counter;
  return <a className={styles.link} href={href} aria-label={label}>{counter}</a>;
}

function LineControls({item, submit, pending, retry}) {
  const {quantity} = item;
  const name = item.product_name + " (" + item.product_id + ")";
  return <div className={styles.controls}>
    {pending || retry ? <strong role="status">Qty {quantity}{pending && " · Updating…"}</strong> : <>
      <div className={styles.stepper}>
        <button type="button" aria-label={"Decrease quantity of " + name}
          onClick={() => submit(item, "decrease")}>−</button>
        <strong role="status">Qty {quantity}</strong>
        <button type="button" aria-label={"Increase quantity of " + name}
          onClick={() => submit(item, "add")}>+</button>
      </div>
      <button type="button" className={styles.remove} aria-label={"Remove " + name}
        onClick={() => submit(item, "remove")}>Remove</button>
    </>}
  </div>;
}

function ShoppingList({items, count, retry, submit, requests, pending, failed}) {
  const {productLinks} = useSlotContext();
  function productName({product_id, product_name}) {
    const href = !pending && productLinks?.[product_id];
    return typeof href === "string" && href ? <a href={href}>{product_name}</a> : product_name;
  }
  return <div className={styles.list}>
    {retry}
    <Progress failed={failed}/>
    {!items ? (!retry && <p>Loading basket…</p>) : <>
      {items.size ? <>
        <p role="status">In basket: {count}</p>
        <ul>
          {[...items.values()].map(item => <li key={item.product_id}>
            <div className={styles.name}>{productName(item)}<small>{item.product_id}</small></div>
            <LineControls item={item} submit={submit} pending={requests.get(item.product_id)?.pending} retry={retry}/>
          </li>)}
        </ul>
      </> : <div className={styles.empty} role="status">
        <Bag/>
        <h2>Your basket is empty.</h2>
        <p>Add a piece from the shop to see it here.</p>
      </div>}
    </>}
  </div>;
}

function Basket() {
  const [items, setItems] = useState(null);
  const [readFailed, setReadFailed] = useState(false);
  const [requests, setRequests] = useState(new Map());
  const queue = useRef(Promise.resolve());

  async function refresh() {
    try {
      const response = await fetch("/graphql", {method:"POST", body:JSON.stringify({query})});
      if (!response.ok) throw Error();
      const {data, errors} = await response.json();
      const rows = data?.basket__current__items;
      if (errors?.length || !Array.isArray(rows)) throw Error();
      setItems(new Map(rows.map(row => [row.product_id, row])));
      setReadFailed(false);
    } catch {
      setReadFailed(true);
    }
  }

  // Serialize all placements, including refreshes. Never replay a POST on a read failure.
  function reload() {
    queue.current = queue.current.then(refresh);
  }
  useEffect(reload, []);

  function track(id, change, error) {
    setRequests(current => {
      const next = new Map(current);
      const previous = current.get(id);
      const pending = (previous?.pending ?? 0) + change;
      const failed = error || (previous?.pending ? previous.failed : null);
      if (pending || failed) next.set(id, {pending, failed});
      else next.delete(id);
      return next;
    });
  }

  function submit({product_id, product_name}, operation, quantity = 1) {
    const event = {type:"basket_change", product_id, operation};
    if (operation === "add") Object.assign(event, {product_name, quantity});
    track(product_id, 1);
    queue.current = queue.current.then(async () => {
      let saved = false;
      try {
        const response = await fetch("/api/forms", {method:"POST", body:JSON.stringify(event)});
        saved = response.ok;
      } catch {
        // A lost response can still mean the change was committed.
      }
      await refresh();
      track(product_id, -1, saved ? null : product_name);
    });
  }

  const activity = [...requests.values()];
  const pending = activity.some(request => request.pending);
  const failed = activity.find(request => request.failed)?.failed;
  const count = items ? [...items.values()].reduce((sum, line) => sum + line.quantity, 0) : "…";
  const retry = readFailed ? <span role="alert">Basket unavailable.{" "}
    <button type="button" onClick={reload}>Reload basket</button>
  </span> : null;
  const list = <ShoppingList items={items} count={count} retry={retry} submit={submit}
    requests={requests} pending={pending} failed={failed}/>;
  return <>
    <ResourcePage>
      <main className={styles.page}>
        <h1>Your basket</h1>
        {list}
      </main>
    </ResourcePage>
    <SlotProxy name="basket.items">{list}</SlotProxy>
    <SlotProxy name="basket.count">{!pending && <BasketCount count={count} linked/>}</SlotProxy>
    <SlotProxy name="product.actions"><AddToBasket items={items} submit={submit} retry={retry} requests={requests}/></SlotProxy>
    <SlotProxy name="header.right">
      {pending && <BasketCount count={count}/>}
      <Progress pending={pending} failed={failed}/>
      {retry}
    </SlotProxy>
  </>;
}

createRoot(document.body).render(<Basket/>);
