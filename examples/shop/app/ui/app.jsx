import {useState} from "react";
import {createRoot} from "react-dom/client";
import {ResourcePage, Slot} from "@datapath/ui-runtime/slots";
import styles from "./shop.module.css";

// Each profile describes its silhouette, hand-painted band and open rim.
const shapes = [
  ["mug", 28, "M115 89 Q114 222 140 222 H222 Q248 222 247 89Z", "M121 135 Q181 157 241 135 M124 169 Q181 191 238 169", 181, 89, 66],
  ["bowl", 32, "M87 116 Q100 222 200 222 Q300 222 313 116Z", "M107 154 Q200 191 293 154 M128 183 Q200 210 272 183", 200, 116, 113],
  ["vase", 54, "M166 49 V87 C166 116 116 105 116 166 Q116 222 156 222 H244 Q284 222 284 166 C284 105 234 116 234 87 V49Z", "M126 147 Q200 174 274 147 M126 178 Q200 205 274 178", 200, 49, 34],
  ["tumbler", 24, "M137 65 L150 206 Q150 222 170 222 H230 Q250 222 250 206 L263 65Z", "M148 114 Q200 136 252 114 M151 150 Q200 172 249 150", 200, 65, 63],
  ["cup", 22, "M104 117 Q104 222 164 222 H198 Q258 222 258 117Z", "M113 159 Q181 180 249 159 M128 188 Q181 203 234 188", 181, 117, 77],
];
const glazes = [
  ["Tide", "#254f70", "#e7dcc8"], ["Ember", "#ad5034", "#e9cfc0"],
  ["Fern", "#426954", "#d5decd"], ["Honey", "#ba7928", "#efe1bd"],
  ["Fig", "#814761", "#e9d8db"], ["Mist", "#527f89", "#d4e4e6"],
  ["Ash", "#515966", "#dbd9d4"], ["Rose", "#bb6363", "#efd8ca"],
  ["Pine", "#1c5657", "#c5d8d0"], ["Dusk", "#554e80", "#dfddec"],
];
const products = Array.from({length:100}, (_, i) => {
  const shape = shapes[i % shapes.length];
  const glaze = glazes[(i + Math.floor(i / 10)) % glazes.length];
  const striped = i % 10 < 5;
  return {
    id: [glaze[0], shape[0], striped ? "stripe" : "plain"].join("-"),
    name: glaze[0] + " " + shape[0],
    price: shape[1] + (striped ? 4 : 0),
    shape, glaze, striped, featured: i % 11 === 0,
  };
});

function Piece({product}) {
  const [, , body, band, x, y, radius] = product.shape;
  const [, color, background] = product.glaze;
  return <svg viewBox="0 0 400 270" role="img" aria-label={product.name}>
    <rect width="400" height="270" fill={background}/>
    <circle cx="200" cy="135" r="112" fill="#fff7df" opacity=".58"/>
    <ellipse cx="208" cy="222" rx="111" ry="13" fill="#563728" opacity=".22"/>
    {x < 200 && <path d="M244 135 C320 96 320 210 236 191" fill="none" stroke={color} strokeWidth="20"/>}
    <path d={body} fill={color}/>
    {product.striped && <path d={band} fill="none" stroke="#fff7df" strokeWidth="13"/>}
    <ellipse cx={x} cy={y} rx={radius} ry={radius / 4} fill="#fff7df"/>
    <ellipse cx={x} cy={y} rx={radius - 7} ry={radius / 5} fill={color}/>
    <ellipse cx={x} cy={y + 3} rx={radius - 10} ry={radius / 7} fill="#24170f" opacity=".4"/>
  </svg>;
}

function productPath(id) {
  return "product/" + encodeURIComponent(id);
}

function ShopActions({basketHref}) {
  return <div className={styles.nav}>
    <Slot name="header.right"/>
    <Slot name="basket.count" context={{href:basketHref}}/>
  </div>;
}

function BasketPage({home}) {
  const productLinks = Object.fromEntries(products.map(({id}) => [id, home + productPath(id)]));
  return <main className={styles.shop}>
    <header>
      <strong>Clay &amp; Coast</strong>
      <a className={styles.back} href={home}>← Continue shopping</a>
    </header>
    <section className={styles.basket}>
      <h1>Your basket</h1>
      <Slot name="basket.items" context={{productLinks}} fallback={<p>Basket unavailable.</p>}/>
    </section>
  </main>;
}

function ProductSummary({product, detail}) {
  const summary = <>
    <Piece product={product}/>
    <small>{product.striped ? "Hand-striped" : "Solid glaze"}</small>
    <div className={styles.price}><h2>{product.name}</h2><strong>${product.price}</strong></div>
  </>;
  return detail ? summary : <a className={styles.product} href={productPath(product.id)}
    aria-label={product.name + (product.striped ? ", hand-striped" : ", solid glaze")}>{summary}</a>;
}

function Shop({productId, home}) {
  const [visible, show] = useState(true);
  const [featured, filter] = useState(false);
  const [reversed, reverse] = useState(false);
  const pieces = products.filter(product => productId ? product.id === productId : !featured || product.featured);
  if (reversed) pieces.reverse();
  return <main className={styles.shop}>
    <header><strong>Clay &amp; Coast</strong><ShopActions basketHref={home + "basket"}/></header>
    <section className={styles.tools}>
      <div>
        <small>Studio shop / {pieces.length} {pieces.length === 1 ? "piece" : "pieces"}</small>
        <h1>{pieces.length ? "Stoneware" : "Product unavailable"}</h1>
      </div>
      {productId ? <a href={home} className={styles.back}>← All pieces</a> : <div>
        <button type="button" onClick={() => filter(!featured)}>{featured ? "All pieces" : "Featured only"}</button>
        <button type="button" onClick={() => reverse(!reversed)}>Reverse order</button>
        <button type="button" onClick={() => show(!visible)}>{visible ? "Hide actions" : "Show actions"}</button>
      </div>}
    </section>
    <section className={productId ? styles.detail : styles.grid}>
      {pieces.map(product =>
        <article key={product.id}>
          <ProductSummary product={product} detail={Boolean(productId)}/>
          {visible && <Slot.ContextProvide value={{productId:product.id}}>
            <Slot name="product.actions" context={{productName:product.name, featured:product.featured}}>
              <aside className={styles.actions} aria-label={product.name + " actions"}>
                <Slot.Each>
                  <div className={styles.action}><Slot.Content/></div>
                </Slot.Each>
              </aside>
            </Slot>
          </Slot.ContextProvide>}
        </article>)}
    </section>
    <footer><strong>Clay &amp; Coast</strong><ShopActions basketHref={home + "basket"}/></footer>
  </main>;
}

function ShopPage() {
  const path = decodeURIComponent(window.resourcePath);
  const detail = path.match(/^\/product\/([^/]+)\/?$/);
  if (detail) return <Shop productId={detail[1]} home={path.endsWith("/") ? "../../" : "../"}/>;
  if (path === "/basket" || path === "/basket/") {
    return <BasketPage home={path.endsWith("/") ? "../" : "./"}/>;
  }
  if (path !== "/") return <p role="alert">Route not found: {path}</p>;
  const params = new URLSearchParams(window.location.search);
  if (params.get("view") === "basket") return <BasketPage home="./"/>;
  return <Shop productId={params.get("product")} home="./"/>;
}

createRoot(document.body).render(<ResourcePage><ShopPage/></ResourcePage>);
