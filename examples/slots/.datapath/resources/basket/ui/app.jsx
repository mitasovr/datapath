import {useState} from "react";
import {createRoot} from "react-dom/client";
import {ResourcePage, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots";
import styles from "./basket.module.css";

function Bag() {
  return <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 8H20L21 21H3ZM8 10V7A4 4 0 0 1 16 7V10" fill="none" stroke="currentColor" strokeWidth="2"/>
  </svg>;
}

function AddToBasket({items, add}) {
  const {productId, productName} = useSlotContext();
  const [quantity, setQuantity] = useState(1);
  if (typeof productId !== "string" || !productId) return null;
  const label = typeof productName === "string" ? "Add " + productName + " to basket" : "Add to basket";
  return <div className={styles.actions}>
    <button type="button" aria-label={label} onClick={() => add(productId, quantity)}>
      <Bag/>Add to basket
    </button>
    <div>
      <button type="button" aria-label="Decrease quantity" onClick={() => setQuantity(n => Math.max(1,n-1))}>−</button>
      <span aria-label="Quantity">{quantity}</span>
      <button type="button" aria-label="Increase quantity" onClick={() => setQuantity(n => n+1)}>+</button>
    </div>
    <strong role="status">In basket: {items.get(productId) ?? 0}</strong>
  </div>;
}

function Basket() {
  const [items, setItems] = useState(new Map());
  const count = [...items.values()].reduce((total, units) => total + units, 0);
  function add(id, quantity) {
    setItems(current => new Map(current).set(id, (current.get(id) ?? 0) + quantity));
  }
  return <>
    <ResourcePage>
      <main className={styles.page}><h1>Your basket</h1><p>In basket: {count}</p></main>
    </ResourcePage>
    <SlotProxy name="product.actions"><AddToBasket items={items} add={add}/></SlotProxy>
    <SlotProxy name="header.right">
      <strong className={styles.counter} role="status"><Bag/>Basket: {count}</strong>
    </SlotProxy>
  </>;
}

createRoot(document.body).render(<Basket/>);
