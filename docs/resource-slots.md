# Compose resource UIs with slots

A slot lets one resource place another resource's React output inside its page.
The [shop](../examples/shop/app/ui/app.jsx) provides
product context and layout. The [basket](../examples/shop/basket/0.4.0/ui/app.jsx)
owns quantities and totals. [Offers](../examples/shop/offers/0.1.0/ui/app.jsx)
shows a dismissible gift-wrap notice on featured products after one simulated
lookup. The basket persists across sessions in DuckDB. The example needs no
credentials, cross-resource grants, external API or database subscriptions.

## Run the shop

The [shop example](../examples/shop/) doubles as the versioned resource
store. Its [app directory](../examples/shop/app/) is the root package with
ID `shop`. The CLI reads each dependency from `<store>/<id>/<version>`
using the exact versions in [app/index.json](../examples/shop/app/index.json).
The build helper stays outside all three packages. No preparation or
package copies are required.

From a source checkout, run these commands at the repository root.
The JS and CSS are checked in. Rebuild only after editing JSX, GraphQL
or CSS using the [frontend toolchain](10-testing.md#frontend).

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
node examples/shop/build.mjs
```

Validate the application without starting any services.

```sh
python3 runtime/cli/datapath.py validate --resource examples/shop/app \
  --resource-store examples/shop --json
```

Check the [local instance rules](../AGENTS.md#local-runtime-operations)
and reuse an existing installation when available. For a new installation,
choose a free port, an unused name and a work directory outside the example
that Docker can access. Everyone on one installation shares the same basket.

```sh
instance=shop
port=3298
python3 runtime/cli/datapath.py instances list --json
python3 runtime/cli/datapath.py status --instance "$instance" --json
```

Status reports an unknown instance for an unused name. For a first
launch with Docker Compose, build the images from the checkout.

```sh
DATAPATH_IMAGE_NAMESPACE="datapath-$instance" DATAPATH_VERSION=dev \
  python3 runtime/cli/datapath.py start --instance "$instance" \
  --resource examples/shop/app --resource-store examples/shop \
  --work-dir "$PWD/.datapath-data/$instance" --port "$port" --base-path /shop --build-images
python3 runtime/cli/datapath.py status --instance "$instance" --json
```

Open [the shop](http://127.0.0.1:3298/shop/) using your selected port.
The gateway mount comes from `--base-path`. The shop uses relative links.

## Compare optional providers

The [compiler test](../runtime/data/tests/test_slot_example.py) runs the
checked-in shop with both providers and uses temporary copies of the root
for the other three compositions. It changes only the dependency pins.
Run the test without changing your installation.

```sh
python3 -m unittest discover -s runtime/data/tests -p test_slot_example.py
```

To try a variant manually, copy only `app/` outside the store and remove
unwanted dependencies from the copy's `index.json`. Use that copy as
`--resource`, keep the same store and use a separate work directory for
each composition. Check status and stop the example before switching.
The runtime rejects retained DuckDB schemas with missing owners.

| Dependencies | Expected result on 100 cards |
| --- | --- |
| Neither provider | No action wrappers, counters or empty panels |
| Basket alone | 100 quantity controls and two shared counters |
| Offers alone | 10 offers after the delay, no actions on the other 90 cards |
| Both | 110 individual wrappers with two contributions on each featured card |

With both providers, try these checks.

1. On a fresh installation both counters show zero. Click a product image or
   name to open its variant at `product/<id>` under the current mount. For example,
   [Fern vase](http://127.0.0.1:3298/shop/product/Fern-vase-stripe)
   opens the hand-striped vase. Reload and select **All pieces**. Increase the quantity
   on the hand-striped Tide mug to two. Reverse the order and select **Featured only**. The same mug retains its quantity.
   Add it once. Its count and both basket totals become two. Other cards
   still show zero.
2. Dismiss its gift-wrap offer. Other offers and the mug's basket controls
   stay active. With offers alone, dismissing the offer hides the whole
   action area for that card.
3. Choose **Hide actions** and then **Show actions**. The quantity resets to
   one and the offer returns. The shared basket total stays at two.
4. Add the same mug once more, then select **All pieces** and add one
   hand-striped Ember bowl. Wait for both counters to show four. Reload.
   The mug shows three units and the bowl shows one.
5. Click the header counter. The [shop basket](http://127.0.0.1:3298/shop/basket)
   shows the same two lines and four units. Reload and select **Tide mug**.
   The shop shows only the hand-striped mug and its three saved units.
   Click the footer counter to return to the same basket. Choose
   **Continue shopping** to see all 100 products.
6. Open the shop basket directly in a new tab.
   It reads the same saved items in a new session. Increase the bowl count
   with **+** and decrease it with **−**. Wait for each update to finish.
   Remove the mug. Reload the shop basket and verify that only the bowl
   remains. Removing the last piece shows the empty state. Return to the
   catalog and check both zero counters.
7. Visit [the unknown offers path](http://127.0.0.1:3298/shop/offers).
   The shop reports **Route not found** even with the offers provider
   installed. Offers appear only in the slots the shop exposes.

Check status and stop the example before switching variants or finishing.
After changing UI sources, rebuild and restart with the same work directory.
See [resource lifecycle](09-source-lifecycle.md) for restart and storage details.

```sh
python3 runtime/cli/datapath.py status --instance "$instance" --json
python3 runtime/cli/datapath.py stop --instance "$instance"
```

## Load the shop catalog

The shop owns the [catalog seed](../examples/shop/app/dbt/seeds/catalog.csv).
Each row defines a variant. Keep `product_id` stable across releases because
saved basket lines and product URLs use it. Use a single URL segment for
each ID, avoiding slashes and the special segments `.` and `..`. Prices are whole dollars.
Use unique `sort_order` values, six-digit hex colors and 0 or 1 for the
striped and featured flags. The UI supplies SVG geometry for mug, bowl,
vase, tumbler and cup.

Deployment loads the seed in `dp_shop` and creates the
[products view](../examples/shop/app/dbt/models/products.sql). The reader
can query [shop__catalog__products](../examples/shop/app/graphql/products.graphql).
The Worker sorts by `sort_order` before filtering or reversing the list.
A CSV change needs a new deployment with the same work directory.
It requires no UI rebuild and leaves the basket journal intact.

A failed catalog read offers **Reload catalog**. Saved basket lines remain
editable while the catalog is unavailable. Product links return when the
catalog loads and the variant still exists.

## Persist a shared basket

Version 0.4.0 uses a single event table. When switching from the earlier
additions-only example, stop the instance and use a fresh working directory.
Keep the previous directory to preserve the original database. The new
example starts empty and does not migrate earlier events.

The basket owns its [form schema](../examples/shop/basket/0.4.0/schemas/basket_change.json)
and [dbt models](../examples/shop/basket/0.4.0/dbt/models/).
Each click posts a `basket_change` to `/api/forms`. The product ID identifies
the variant. An `add` event carries a positive quantity (1–999) and a label
from the slot, falling back to the ID. A `decrease` subtracts one unit down to
zero. A `remove` clears the entire line regardless of quantity.
The list shows the name and ID because variants can share a name.
A product stays in the basket even if the host stops displaying it.

The `datapath_table` materialization retains all three operations in `changes`.
SQL computes a running quantity per product since the last removal, using
sequence order even for identical timestamps. Extra decreases at zero have
no effect on future additions. `to_journal` and `wide` select the latest name
and quantity. The projection omits lines with zero units.
Only [current items](../examples/shop/basket/0.4.0/graphql/items.graphql)
are published to the reader. Both counters sum units across all lines.

Opening the page only reads. The provider queues clicks and reads the projection
after each submission. Wait for **Updating…** to finish before leaving the
page. If a refresh fails, the last confirmed counts remain
visible. **Reload basket** only repeats the read. Check the saved quantity
before repeating an uncertain submission. Other sessions see changes on their
next read. No payment, per-user identity or background refresh is involved.

## Declare the public contract

Agree on the exact names and the meanings of context fields. The
[shop manifest](../examples/shop/app/index.json) declares
the slots once, including those repeated on every card.

```json
{
  "script": "ui/bundle.js",
  "styles": "ui/bundle.css",
  "slots": {"hosts": ["product.actions", "header.right", "basket.count", "basket.items"]}
}
```

Put this object in `ui` in `index.json`. In the basket's UI object use
`"slots": {"provides": ["product.actions", "header.right", "basket.count", "basket.items"]}`.
Offers declares only `product.actions` under `provides`. A resource can
declare both roles. The root manifest selects packages with exact
`dependencies` pins. The host matches all reachable providers by name,
including transitive dependencies, once per resource. Keep peer IDs and
private schemas out of UI logic. A slot supplies no data permissions.

| Slot | Fields supplied by this shop | Output |
| --- | --- | --- |
| `product.actions` | Stable string `productId`, string `productName`, boolean `featured` | One action area per product |
| `header.right` | Empty object | Notices and controls outside the link, such as retry |
| `basket.count` | Optional relative `href` | Total in the header and footer, linked when supplied |
| `basket.items` | Optional `productLinks` object mapping product IDs to relative URLs | Shopping list, including loading, empty and error states |

The [shop UI](../examples/shop/app/ui/app.jsx) reads `window.resourcePath`
to select the catalog, product or basket page. Even when mounted under
`/org/product`, the shop sees `/basket` at `/org/product/basket`.
It passes `./basket` from the catalog or `../basket` from a product page to
both counters. The shop owns the return link and places `basket.items`
on the destination page. Product and basket pages also accept a trailing
slash and adjust links for the extra directory level. The catalog opens
at the mount with a trailing slash.
The provider renders [relative anchors](24-resource-ui.md#resource-location)
inside its own placements. The shop supplies relative `product/<id>` links for
its small public catalog on each basket visit. Previously saved items get
links too. Missing products keep their saved names as plain text.
The provider owns the query. Its standalone view is available only when
the provider itself is launched as a root. It withdraws the linked count
while additions are pending and reports
progress through `header.right`. Without a provider, the links disappear and
a direct visit to the shop basket shows an unavailable message. Embedded
providers have no access to the page location or history.

## Place and decorate contributions

Bundle the adapter from `@datapath/ui-runtime/slots` with React and ReactDOM.
The [example builder](../examples/shop/build.mjs) uses the frontend workspace.
Mount one React root per resource. Put the page inside `ResourcePage`.

```jsx
import {ResourcePage, Slot} from "@datapath/ui-runtime/slots"

function ShopActions() {
  return <>
    <Slot name="header.right"/>
    <Slot name="basket.count" context={{href: "./basket"}}/>
  </>
}

function Shop({products}) {
  return <ResourcePage>
    <header><ShopActions/></header>
    {products.map(product =>
      <article key={product.id}>
        <h2>{product.name}</h2>
        <Slot.ContextProvide value={{productId: product.id}}>
          <Slot name="product.actions"
                context={{productName: product.name, featured: product.featured}}>
            <aside>
              <Slot.Each><div><Slot.Content/></div></Slot.Each>
            </aside>
          </Slot>
        </Slot.ContextProvide>
      </article>
    )}
    <footer><ShopActions/></footer>
  </ResourcePage>
}
```

- A bare `Slot` shows all contributions. Use one `Slot.Content` inside a
  wrapper to group them. Enclose the template in `Slot.Each` to repeat
  that wrapper for each nonempty provider.
- The outer slot stays registered when empty. Decoration disappears while
  nothing is available. To show a substitute, set `fallback={<small>No actions</small>}`
  on `Slot`. This can also appear during loading or failure.
- The host counts permitted elements and nonblank text after filtering.
  It cannot measure CSS visibility. Return `null` to withdraw content.
  Each placement remembers the order in which contributions first filled
  it. A returning contribution recovers its position.
- Use stable keys. Reordering siblings preserves local state. Removing
  a card releases its placement. Its return creates a fresh local branch.
- Pass plain JSON objects. Context overrides are shallow. A nested object
  replaces the previous value for that field. Omit optional fields instead
  of sending `undefined`. Functions, dates, getters, cycles, nonfinite
  numbers and oversized values can invalidate the placement. Keep context
  small enough for the [Worker transport](24-resource-ui.md) and share only
  fields intended for every matching provider.

## Supply a contribution

Place each `SlotProxy` outside `ResourcePage` so it can register even when
the page stays unmounted. Read placement-specific values inside the
repeated child. This minimal in-memory snippet illustrates placement sharing.
The runnable provider reads the persistent projection described above.

```jsx
import {useState} from "react"
import {createRoot} from "react-dom/client"
import {ResourcePage, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots"

function Action({add}) {
  const {productId} = useSlotContext()
  if (typeof productId !== "string" || !productId) return null
  return <button type="button" onClick={add}>Add to basket</button>
}

function Count({total}) {
  const {href} = useSlotContext()
  const label = <strong>Basket: {total}</strong>
  return typeof href === "string" && href ? <a href={href}>{label}</a> : label
}

function Basket() {
  const [total, setTotal] = useState(0)
  return <>
    <ResourcePage><h1>Your basket ({total})</h1></ResourcePage>
    <SlotProxy name="product.actions">
      <Action add={() => setTotal(n => n + 1)}/>
    </SlotProxy>
    <SlotProxy name="basket.count"><Count total={total}/></SlotProxy>
  </>
}

createRoot(document.body).render(<Basket/>)
```

The full example stores totals by product above the proxies and the selected
quantity inside each action. First demand starts one isolated Worker per
provider for the session. Its React tree survives the removal of its last
placement. Clean up branch effects on unmount and guard against late results.
Keep shared requests above the proxy. Use [React UI limits](24-resource-ui.md#react-capabilities)
for styling, events and storage. Each resource styles its own output.

## Diagnose an empty slot

Check the selected root, version pins, matching roles and live proxy first.
An unfilled host is valid. An undeclared placement or duplicate proxy is
rejected. Inspect the console for invalid context, provider failure or a
recursive path. The host stops a recursive branch and leaves siblings active.
[Graph diagnostics](resource-graph.md#read-the-result) explain unmatched
providers and potential cycles. The compiled registry lists possible matches.
A provider can still return `null` for one card and render on another.
