import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {ResourcePage, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots";
import styles from "./offers.module.css";

function GiftWrap({ready}) {
  const {featured} = useSlotContext();
  const [dismissed, dismiss] = useState(false);
  if (!ready || featured !== true || dismissed) return null;
  return <div className={styles.offer}>
    <svg viewBox="0 0 24 24" width="21" height="21" aria-hidden="true">
      <path d="M4 12V21H20V12M2 8H22V12H2ZM12 8V21M12 8C12 0 3 2 6 6Q7 8 12 8C12 0 21 2 18 6Q17 8 12 8"
        fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round"/>
    </svg>
    Free gift wrap
    <button type="button" onClick={()=>dismiss(true)} aria-label="Dismiss offer">×</button>
  </div>;
}

function Offers() {
  const [ready, setReady] = useState(false);
  // Simulate one asynchronous lookup shared by all placements.
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), 350);
    return () => clearTimeout(timer);
  }, []);
  return <>
    <ResourcePage><main className={styles.page}><h1>Offers</h1><p>Free gift wrap on featured pieces.</p></main></ResourcePage>
    <SlotProxy name="product.actions"><GiftWrap ready={ready}/></SlotProxy>
  </>;
}

createRoot(document.body).render(<Offers/>);
