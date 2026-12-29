# Compose resource UIs with slots

A slot lets one resource place another resource's React output inside its page.
The [shop](../examples/slots/.datapath/resources/shop/ui/app.jsx) provides
product context and layout. The [basket](../examples/slots/.datapath/resources/basket/ui/app.jsx)
owns quantities and totals. [Offers](../examples/slots/.datapath/resources/offers/ui/app.jsx)
shows a dismissible gift-wrap notice on featured products after one simulated
lookup. All three use local memory. The example needs no credentials, data
grants, external API or database subscriptions.

## Run the four compositions

Use a source checkout with Python, Docker Compose and the
[frontend toolchain](10-testing.md#frontend). Run these commands from the
repository root in the same shell. The built JS and CSS are checked in.
To rebuild after editing JSX or CSS, run these first.

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
node examples/slots/build.mjs
```

[Prepare the example](../examples/slots/prepare.py) in a new directory.
The helper copies the same shop four times and changes only its dependency
pins. All variants use the same [versioned store](resource-graph.md#launch-an-application).
The store can contain unused packages. Removing a dependency from a manifest
makes it unreachable here. Deleting a required package from the store would
make validation fail.

```sh
demo=$(mktemp -d)
python3 examples/slots/prepare.py "$demo/packages"
for variant in none basket offers both; do
  python3 runtime/cli/datapath.py validate --resource "$demo/packages/$variant" \
    --resource-store "$demo/packages/store" --json
done
```

Choose an unused instance name and port. Use a directory shared with Docker.
The working directory must be separate from both the packages and the store.
Check [local instance rules](../AGENTS.md#local-runtime-operations) before
starting another instance. The first launch builds the gateway and Worker
from the checkout in a dedicated local image namespace.

```sh
instance=slots-demo
port=3297
python3 runtime/cli/datapath.py instances list --json
python3 runtime/cli/datapath.py status --instance "$instance" --json
```

For an unused name, status exits nonzero and prints an unknown instance
diagnostic even with `--json`. If the name is already in use,
choose another before proceeding. Use the same shell function for each run.

```sh
run_slots() {
  local operation="$1" variant="$2"
  shift 2
  DATAPATH_IMAGE_NAMESPACE="datapath-$instance" DATAPATH_VERSION=dev \
    python3 runtime/cli/datapath.py "$operation" --instance "$instance" \
    --resource "$demo/packages/$variant" --resource-store "$demo/packages/store" \
    --work-dir "$demo/work" --port "$port" --base-path /demo "$@"
}
run_slots start none --build-images
python3 runtime/cli/datapath.py status --instance "$instance" --json
```

Open [the shop](http://127.0.0.1:3297/demo/) using your selected port.
Run one command at a time in the table. Check status before each restart,
wait for a healthy endpoint and reload the page after switching variants.

| Composition | Command | Expected result on 100 cards |
| --- | --- | --- |
| Neither provider | First launch above | No action wrappers, counters or empty panels |
| Basket alone | `run_slots restart basket` | 100 quantity controls and two shared counters |
| Offers alone | `run_slots restart offers` | 10 offers after the delay, no actions on the other 90 cards |
| Both | `run_slots restart both` | 110 individual wrappers with two contributions on each featured card |

With both providers, try these checks.

1. Increase the quantity on the hand-striped Tide mug to two. Reverse the
   order and select **Featured only**. The same mug retains its quantity.
   Add it once. Its count and both basket totals become two. Other cards
   still show zero.
2. Dismiss its gift-wrap offer. Other offers and the mug's basket controls
   stay active. With offers alone, dismissing the offer hides the whole
   action area for that card.
3. Choose **Hide actions** and then **Show actions**. The quantity resets to
   one and the offer returns. The shared basket total stays at two.
4. Open [the basket page](http://127.0.0.1:3297/demo/basket) directly.
   It shows **Your basket** with a fresh total of zero. A new page starts a
   new session. The embedded buttons never navigate to this page.
   [The offers page](http://127.0.0.1:3297/demo/offers) is also available
   when its dependency is reachable.

Stop the example when finished. Keep the directory while using the instance.
After changing a resource, rebuild and prepare a fresh set of copies.
See [resource lifecycle](09-source-lifecycle.md) for restart and storage details.

```sh
python3 runtime/cli/datapath.py status --instance "$instance" --json
python3 runtime/cli/datapath.py stop --instance "$instance"
```

## Declare the public contract

Agree on the exact names and the meanings of context fields. The
[shop manifest](../examples/slots/.datapath/resources/shop/index.json) declares
the slots once, including those repeated on every card.

```json
{
  "script": "ui/bundle.js",
  "styles": "ui/bundle.css",
  "slots": {"hosts": ["product.actions", "header.right"]}
}
```

Put this object in `ui` in `index.json`. In the basket's UI object use
`"slots": {"provides": ["product.actions", "header.right"]}`.
Offers declares only `product.actions` under `provides`. A resource can
declare both roles. The root manifest selects packages with exact
`dependencies` pins. The host matches all reachable providers by name,
including transitive dependencies, once per resource. Keep peer IDs and
private schemas out of UI logic. A slot supplies no data permissions.

| Slot | Fields supplied by this shop | Output |
| --- | --- | --- |
| `product.actions` | Stable string `productId`, string `productName`, boolean `featured` | One action area per product |
| `header.right` | Empty object | Two placements of the same total |

## Place and decorate contributions

Bundle the adapter from `@datapath/ui-runtime/slots` with React and ReactDOM.
The [example builder](../examples/slots/build.mjs) uses the frontend workspace.
Mount one React root per resource. Put the page inside `ResourcePage`.

```jsx
import {ResourcePage, Slot} from "@datapath/ui-runtime/slots"

function Shop({products}) {
  return <ResourcePage>
    <header><Slot name="header.right"/></header>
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
    <footer><Slot name="header.right"/></footer>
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
repeated child. This minimal provider shares one count across placements.

```jsx
import {useState} from "react"
import {createRoot} from "react-dom/client"
import {ResourcePage, SlotProxy, useSlotContext} from "@datapath/ui-runtime/slots"

function Action({add}) {
  const {productId} = useSlotContext()
  if (typeof productId !== "string" || !productId) return null
  return <button type="button" onClick={add}>Add to basket</button>
}

function Basket() {
  const [total, setTotal] = useState(0)
  return <>
    <ResourcePage><h1>Your basket ({total})</h1></ResourcePage>
    <SlotProxy name="product.actions">
      <Action add={() => setTotal(n => n + 1)}/>
    </SlotProxy>
    <SlotProxy name="header.right"><strong>Basket: {total}</strong></SlotProxy>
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
