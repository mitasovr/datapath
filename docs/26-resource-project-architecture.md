# Datapath as an application player — DP-88718

This is the working decision record for a future epic. Keep question numbers
stable. Update answers in place, explain superseded choices, retain resolved
questions and append new ones. Readiness describes the decision, independent
of implementation. Examples illustrate intent. They do not define new APIs.

| Readiness | Questions | Meaning |
| --- | --- | --- |
| Decided | 1, 2, 4, 6, 12, 18, 19, 20 | Principle agreed |
| Partial | 3, 5, 7, 8, 14, 15, 17 | Direction agreed, details remain |
| Open | 9 | A choice is needed |
| Deferred | 10, 11, 13, 16, 21 | Revisit with a concrete need |

## Baseline on main at e649ace

[DuckDB support](duckdb-rest.md) shipped in stages through DP-83C80 and
DP-99F07. The former proposal to start by building a DuckDB connector is
obsolete. At this baseline the options included a read-only existing file,
an in-memory REST source and a managed resource file. Question 19 records
the replacement of these alternatives and the separate SQLite transition.
Changing storage modes requires an explicit migration.

The Rust DuckDB service owns each managed file during normal operation.
Concurrent operations share an engine and use individual connections.
NDC reads use read-only transactions. Journal submissions serialize per file.
Offline dbt deployment builds a checkpointed copy under an exclusive lock
and replaces the original only on success. A live REST scan belongs in a view.
The source is external and can change without a database commit.

[Hacker News](../examples/basic/hacker_news/index.json)
is a working reference. A managed connection mounts the Algolia feed as
hn.front_page. The front_page dbt view combines live stories and read_state
from read_events via read_journal. Hasura v3 publishes the result through
the DuckDB NDC service. The UI posts read decisions through Form API and
queries the published view again. Read flags are shared. Startup and refresh
do not create journal events.

## Application composition and scope

The platform manager launches one application instance from one root resource.
The root and its transitive dependencies define the application. Question 20
supersedes the separate project definition. References to projects in the
current CLI and storage contracts describe the existing implementation.
Example dependency graph for discussion

~~~text
my_shop → shop, analytics
shop → auth, cart, payments, catalog
cart → auth, catalog
analytics → catalog
~~~

The analytics dependency of my_shop can contribute UI without editing
shop. An installed CRM stays outside the project even if it uses auth.
These names describe roles in an example. Apply [resource independence](05-resource-model.md#resource-independence)
to implementations. Use public contracts and authorized bindings. Never
special-case a peer by ID, private schema, route, label or GraphQL root.

Two stores built from the same packages keep separate orders, files, settings,
credentials, queues, import progress and migrations. An application instance
means one application with its own data. A CLI instance names a launch environment.
Each application instance has one DuckDB file with a schema per resource.
Question 19 covers the transition from the current per-resource files.

## 1. What is a resource?

**Decided.** Authors independently version and distribute any combination of
sources, data, SQL models, forms, journals, event handlers and UI. A single
table or a whole application is valid. There is no prescribed decomposition.

- Optional UI uses an empty slot. For data that needs both sales and advertising,
  publish a separate reporting resource with two required dependencies. Keep
  the base models free of large conditional branches for absent inputs.
  Revisit optional dependencies only if a real composition becomes awkward.
- No universal provider interface for now. Multiple payment providers can
  contribute buttons to a common slot. A shared payment confirmation event
  could feed an orders journal. Event format, authority to confirm a payment
  and delivery guarantees still need a scenario under questions 4, 5 and 8.

## 2. How many instances of a resource can a project use?

**Decided.** One instance and one version per application instance. The resource models
multiple accounts internally, for example accounts and files.account_id.
Consumers see one public shape. Drop the earlier proposal for runtime aliases
and dependency selection among multiple instances of one resource.

## 3. How do we resolve versions and find implicit dependencies?

**Partial.** Authors own completeness, semantic compatibility and integration
tests. Default to an exact version. Allow explicit major or major/minor
constraints, illustrated by 1.x, 1.3.x and exact 1.3.2. Syntax and the choice
among multiple compatible releases remain open. Different roots can pick
different versions. Installing a package alone does not upgrade a project.

**First implementation (DP-35071, 2b22a53).** The offline resolver uses
numeric `manifestVersion` and a SemVer `version`. Run
`datapath resources resolve --catalog examples/resource-catalog --root shop --json`.
Resolve a selected root ID from a local
directory of resource manifests. Start with exact version requirements and
one available version per resource ID. Keep package versions separate from
manifest format versions. Only reachable resources enter the graph.
For application launch, the CLI now resolves exact pins from
a versioned store (question 20). Remote registries and range selection are later work.

Reject an unsatisfiable graph before launch. Report both paths, for example
shop → cart → auth 1.3.0 and shop → payments → auth 1.3.1 with exact pins.
Never silently add a second auth schema. Overlapping ranges need one common
version. See question 14 for the agreed validation policy.

Resolve names in the compiled project before assigning ownership. For example,
hn.front_page resolves to a REST mount in the current example. Its spelling
does not establish a dependency on a resource named hn. Follow SQL scope,
dbt references, mounted catalogs, public contracts, project bindings and
published metadata to the actual object. A local alias, an unresolved name
and a bound external object need different diagnostics. A transitive source
can disappear on upgrade. Stable public views can help. The earlier proposal
for mandatory imports and exports on every table remains deferred.

## 4. Who can change data?

**Decided.** In the target model resources may read project data, including
joins. This design goal does not grant current Workers or SQL models access
to private peers. A resource cannot issue arbitrary INSERT, UPDATE or DELETE
even against its own journal. A user action appends through the owner's
[Form API type](16-form-api.md). This supersedes unrestricted writes to one's
own schema. A resource SQL model derives current state and Hasura publishes it.
Keep source and edit joins out of the Worker.

| Entity | Field | Value | Event order |
| --- | --- | --- | --- |
| 123 | name | Apple | 1 |
| 123 | price | 100 | 2 |
| 123 | price | 120 | 3 |
| 123 | deleted | true | 4 |

The third event yields price 120. The fourth hides the entity. The earlier
ReplacingMergeTree analogy concerned latest-value selection only. Retain the
history. This example does not require one universal physical event shape.
Use the [required dbt macros](21-append-only-field-journals.md#required-approach-for-all-journaled-tables)
for every history table including typed events. The reference uses
datapath_table, to_journal and wide. Stop for a contract decision if the
driver or macros cannot express the required semantics.

Managed DuckDB submissions have one destination and one database transaction
per batch. Fan-out and writeCheck are unsupported. For a future cross-resource
action, the recipient would explicitly subscribe and append to its own
declared journal. Verify authority, delivery and idempotency first.
[PDF processing and SQLite Resource Events](resource-events.md) are precedents.
They do not supply a DuckDB event bus. Imports and model rebuilds are separate
from user edits and confer no journal mutation rights.

## 5. Who guarantees the integrity of a cross-resource workflow?

**Partial.** Each operation has one owner. The cart owns its button even on
a store page. A customer fills a cart, proceeds to payment, and the payment
resource reads the items, guides payment and records confirmation. The UI and
accepted orders view read that fact. This example still needs a payment design.

Document when to protect a form against duplicate submissions. Proposed
behavior disables submission while pending, retains the attempt UID across
retries and rotates it on confirmed success. Check duplicates at the write
boundary. A server-generated event ID alone cannot identify a retried attempt.

Open issues include a lost response, duplicate delivery, concurrent edits to
one field, recovery after interruption and the point at which the charged
items and amount become fixed. A cart may change in another tab. The current
DuckDB transaction boundary does not span resources or external payments.

## 6. Can adding a dependency change the application?

**Decided and implemented.** Adding a reachable dependency can add content
to existing placements. Authors test the resolved composition. The registry
matches declared names across the graph. Providers register live proxies.
Consumers control layout and optional fallback. A bare slot shows matching
contributions in first-fill order. Repeated placements render independently,
such as a basket total in both header and footer. One Slot handles both
single and multiple contributions.

## 7. How do slots inherit context and report content?

**Implemented for React.** Context is JSON only. Merge objects shallowly. Nested context
overrides matching fields and inherits others. A nested object replaces
the entire previous value for that key. Reject unsupported values instead
of silently stripping them.
A local currency can change EUR to USD while retaining productId. JSX here
uses the React adapter for the placement protocol.

The outer Slot owns the placement even when its decoration is hidden.
This supersedes separate named IfNotEmpty checks. The provider function
stays inside its Worker. The host routes messages and DOM updates. Two
products may give different answers for the same name. See question 17
for cleanup.

### First visual demonstration after root launch

The [working example and author guide](resource-slots.md) compare the same
shop with neither provider, basket only, offers only and both providers.
Reordering preserves keyed quantities. Removing a card releases its local
state while both counters share the basket. The shop supplies its own
`basket` route to both counters and a map of relative product links to
`basket.items`. The provider renders the saved list with those links in the
shop and with plain labels when launched as a root itself. A dependency-only
wrapper still shows the no-UI placeholder.

### One tree per resource

Declare slot names in the manifest for discovery.
Names do not require separate entry scripts. Start one UI bundle per provider
Worker. In the React adapter, mount one application tree and let SlotProxy
repeat its children for each matching placement under a common BasketProvider.
Use ResourcePage for standalone page content. Mount its children only when opened as a page. Slot
providers share the same application tree without starting the page.

The consumer supplies explicit context to a named slot. The host routes
mount, update and unmount messages with a stable placement identity and
serializable context. The provider adapter wraps each keyed child in its
own SlotContext provider. A button can read both the shared basket and its
own product ID. Never store a single current product in the shared basket.
Keep React objects, DOM nodes and callbacks local to their Worker.

The [host session](../runtime/frontend/packages/ui-runtime/src/resource-session.ts)
routes filtered Remote DOM output and events between isolated destinations.
A proxy renders a keyed branch per placement inside its own Worker.
The shared provider tree survives removal of the last placement.

### Agreed consumer placement and teaching example

A bare Slot renders all contributions. With children, display the decoration
only when content exists. Slot.Content selects its destination. Slot.Each
repeats a template once per nonempty provider, with Slot.Content scoped to
that provider. Without Each, Content renders all contributions together.
An optional fallback can replace empty output. The placement stays registered
when empty so asynchronous content can appear without a second mount.

Shop UI (consumer)

~~~jsx
function ShopActions() {
  return <>
    <Slot name="header.right" />
    <Slot name="basket.count" context={{href: "./basket"}} />
  </>
}

function Shop({ products }) {
  return (
    <ResourcePage>
      <header><ShopActions /></header>
      {products.map(product => (
        <article key={product.id}>
          <h2>{product.name}</h2>
          <Slot name="product.actions" context={{ productId: product.id }}>
            <footer>
              <Slot.Each>
                <div className="action"><Slot.Content /></div>
              </Slot.Each>
            </footer>
          </Slot>
        </article>
      ))}
      <footer><ShopActions /></footer>
    </ResourcePage>
  )
}
~~~

Basket UI (provider, with application-specific basket helpers)

~~~jsx
function Basket() {
  return (
    <BasketProvider>
      <ResourcePage><BasketPage /></ResourcePage>
      <SlotProxy name="product.actions"><AddToBasket /></SlotProxy>
      <SlotProxy name="header.right"><BasketStatus /></SlotProxy>
      <SlotProxy name="basket.count"><BasketCount /></SlotProxy>
      <SlotProxy name="basket.items"><ShoppingList /></SlotProxy>
    </BasketProvider>
  )
}

function AddToBasket() {
  const { productId } = useSlotContext()
  const { add } = useBasket()
  return <button onClick={() => add(productId)}>Add to basket</button>
}
~~~

Slot.ContextProvide can supply common inherited fields. A placement may
override them locally. Test a provider that initially returns null, loads
once, shows content and then becomes empty again.

### Two-sided declarations and validation (agreed)

Declare every used name by role in index.json. Resources without slots
may omit ui.slots. Visibility spans the entire resolved application graph,
including siblings and transitive resources. Index shared dependencies once. The shop declares places it hosts and
the basket declares names it fills. A resource can do both. These fragments
are the values of `ui.slots` in the respective manifests.

~~~json
{"hosts": ["product.actions", "header.right", "basket.count", "basket.items"]}
~~~

~~~json
{"provides": ["product.actions", "header.right", "basket.count", "basket.items"]}
~~~

- Check declaration shape, nonempty names and duplicates within a role.
  Multiple resources may host or fill the same name. One declaration covers
  all repeated placements, including conditional placements.
- During offline graph resolution, index declarations of reachable resources
  only. Warn once per provided name with no matching host in this composition.
  Show the provider path and suggest close spellings without binding them.
  An unfilled host is a valid extension point. Avoid pairing warnings when
  validating a package alone without a selected application.
- At registration, check the actual name and role against the calling
  resource's own declarations. Reject only the undeclared placement or proxy
  with a diagnostic. Check before forwarding context. Dynamic selection among
  declared names is allowed. No JS source analysis or new data grants.
- A match only establishes potential compatibility. Never require every
  declaration to mount, or every mounted provider to render content. A
  conditional page, a missing product discount or no current placements is
  valid. Context shape and rendered availability are separate concerns.

### Cycles and ordering

Check package dependency cycles as hard errors. Also check for potential
slot cycles by following host-to-provider matches across declarations.
Report the named paths as warnings. Matching roles alone cannot prove
nesting because a hosted slot may occur only on a standalone page.
The resolved graph contains one resource per ID. Shared dependencies are
indexed once and conflicting version pins fail validation. A second placement
can refer to that same resource without introducing a second package.

At render time, reject any provider whose ID already occurs on the active
path, including the page resource. This blocks self-placement and A → B → A
even when the second contribution of A uses another slot and would terminate.
This conservative rule bounds nesting without inspecting provider code.
Log the skipped match and continue with other providers and sibling cards.
A provider may appear on any number of separate sibling paths.

**Agreed.** Each placement orders providers by their first nonempty output
after host filtering. Ordinary updates keep that order. A temporarily empty
contribution recovers its original position when it returns. If the proxy
unregisters, release its DOM and retain just its position until the consumer
removes the slot. A new placement starts with an empty order.

The host counts a permitted element or nonblank text as content. A nested
slot contributes only when filled or showing fallback. This check uses the
filtered tree, without measuring CSS visibility or mounting a second copy.
The host tracks pending, empty and failed branches separately. While no
branch has content, the consumer shows only its optional fallback.

### Worker lifetime and cost

Start one Worker per UI resource lazily on first demand. Keep it until the
application session ends. Unmount individual placements and release their
listeners independently. Do not start unused providers. Measure first
placement latency, idle timers and memory before revisiting shared Workers.
Sharing one Worker across SES compartments was considered and deferred.
Compartments separate globals but would share an event loop and termination.
The [current entry](../runtime/frontend/packages/ui-runtime/src/resource-worker-entry.ts)
also exposes Worker timer handles and creates a DOM and evaluates a bundle
per resource. A shared implementation would need scoped timer ownership,
cleanup and failure handling. Compare these costs with the baseline.

### Implementation sequence under DP-88718

| Task | Deliverable | Acceptance milestone |
| --- | --- | --- |
| DP-31A8A | Manifest validation and application registry | Detect unmatched contributions and possible cycles offline |
| DP-13825 | Isolated Remote DOM placement and lazy Worker | Click a basket button inside the shop without opening the basket page |
| DP-274D5 | Context and repeated placements | Select the correct product after filtering and update both counters |
| DP-B004E | Conditional content and multiple providers | Render only nonempty wrappers in fill order, including delayed results |
| DP-C2163 | Runnable example and author guide | Compare the same shop with absent, alternate and multiple providers |

All five stages are implemented. The registry identifies candidates.
Only a live matching proxy can fill a placement. Missing or failed providers
leave other contributions available. Context carries no grants or credentials.
Embedded providers can render [relative links](24-resource-ui.md#resource-location)
within the page resource and have no page location bridge. The root owns
all page routes as described in question 21. Database notifications remain separate.

## 8. Where are the trust boundaries?

**Partial.** Resources describe retrieval and display. The target forbids
independent export of user data. Review exceptions individually. Shared
project reads leave end-user permissions unresolved. No cross-project transfer
has been authorized. Secrets belong in trusted host UI outside the resource.
Only public client parameters may ship in a package.

Current [REST connections](duckdb-rest.md#rest-connections) separate the
connector, connection and mount. A suggested domain grants no access. Testing
makes a real request and live use requires separate activation. Review the
approved origin, operations, credential scope, activation changes and who can
access shared setup. Keep credential values out of the Worker and reports.
This is a precedent for explicit host mediation, not approval of payment frames.

For payments consider declaring an iframe origin and a schema for amount,
currency and order ID. Even a valid string could contain unrelated data.
Verify provenance, recipient and actual outgoing values. Google OAuth,
other connectors and unrestricted text entry require their own assessment.
Check SQL, extensions, files, CSS, UI, imports and background jobs. Review
[DuckDB security](https://duckdb.org/docs/current/operations_manual/securing_duckdb/overview)
and the [current trusted-resource UI boundary](24-resource-ui.md).
The [consumer review skill](../.agents/skills/review-resource-safety/SKILL.md)
provides advisory checks. Isolation guarantees for untrusted packages remain open.

## 9. What happens when a resource leaves the graph?

**Open.** The [launcher](09-source-lifecycle.md) resolves the selected root's
reachable dependencies at startup. The [management API proposal](25-resource-management-api.md)
separates detachment from data deletion. Recovery semantics for a removed
dependency in the shared database remain open.

### Proposed minimum lifecycle for discussion

1. Select a root or add a dependency through a fork or wrapper. Resolve the graph before activating it. For a
   first installation initialize its schema. If retained data exists, check
   ownership and compatibility before offering explicit reuse. A matching
   schema name alone cannot authorize adoption by a replacement package.
2. Preview removal by recomputing reachability from the selected root.
   Removing a direct requirement may leave a transitive path. Show why.
   Reject forced removal of a required dependency with the paths that need
   it. Keep shared dependencies and list newly unreachable resources.
   A root with no dependencies is valid. Removing the root itself concerns the whole instance.
3. Validate the remaining composition as on a clean install. Report broken
   models, bindings, grants, routes and pending work. A leftover catalog schema
   must not silently satisfy an undeclared analytics dependency. If the check
   fails, keep the active composition unchanged.
4. On actual detachment stop new submissions, subscriptions, scheduled work
   and external calls for departing resources. Remove their routes, slots,
   published fields and access grants. Preserve journals, files and recovery
   positions by default. Keep retained data outside active resolution. Decide
   how to enforce that boundary in one database. Do not silently drop events
   or replay external effects on reattachment.
5. Treat package eviction and irreversible erasure as separate decisions.
   A package may still serve another project. Erasure authority and historical
   retention remain deferred under question 16. Add a separate temporary
   disable mode only if a concrete scenario requires it.

### Cases requiring an owner decision

- Removing analytics should hide its widget without changing shop. Should
  re-adding it restore prior settings and require renewed connection consent?
- If orders reads payments directly, detachment breaks history. If orders
  journals confirmations, old orders may survive independently. Should the
  manager block removal until outstanding confirmations settle? An alternative
  is to stop new payments while still processing pending ones.
- Should retained history be inaccessible, explicitly restored, or available
  as a read-only archive? A view over live REST can still initiate network
  requests. Decide whether an archive would contain only local facts.

## 10. How should upgrades and migrations work?

**Deferred.** General upgrades are postponed. The specific storage transition
in question 19 remains planned. Candidate design for reproducibility: immutable packages identified
by ID, version and hash, constraints in each resource and an exact graph
with hashes in a possible lockfile. A reusable build could record runtime compatibility,
SQL and migration plans, GraphQL metadata, UI and slot registry and required
settings. Instances could select builds. Formats remain provisional.

Upgrade shop-test first while shop-a stays on its earlier build. Consider
backup, migration order, partial failure, checks before activation and data
compatibility on rollback. Rebuilding views over older events may suffice.
What if event formats change, old UI remains open or work is queued?
The current managed-file replacement protects one deployment. It does not
establish project-wide rollback or migrate existing read-only files in place.

## 11. How should a project be cloned?

**Deferred.** Distinguish fresh creation, cloning, backup and restoration.
Decide which files, journals, schedules, accounts, credentials, activation
records and pending tasks move. A test copy could replay a payment or send
a real email. Consider blocking external effects until explicitly configured.

## 12. Can a resource contain only data?

**Decided.** Yes. All consumers of one version share one physical immutable
dataset, such as a country list. Each version has its own data. User journals
stay separate. DP-F2280 supports data-only resources using dbt seeds. Each
installation loads a local copy into its managed file. Physical sharing across
installations and read-only access remain implementation questions.

## 13. What does composition cost?

**Deferred.** Revisit lazy loading, Worker count, repeated reads, nested slots,
journal projections, background execution and mobile constraints when a
measurable workload justifies it.

## 14. How should authors and consumers validate a composition?

**Partial.** The following policy is agreed for the target validator.
Coverage of the current compiler must be assessed separately.

| Evidence | Outcome |
| --- | --- |
| Conflicting versions or missing required dependency | Error with dependency paths |
| Conflicting database namespace claims anywhere in the resolved graph | Error with the name, owners and dependency paths |
| Confirmed missing relation or column in the resolved schema | Error |
| Invalid declared GraphQL operation against the published schema | Error |
| Proven use of an undeclared transitive dependency | Warning |
| Unused declared dependency with sufficient evidence | Warning |
| Unresolved or dynamic reference | Diagnostic describing uncertainty |
| Data semantics, such as euros versus cents with the same SQL type | Author tests with expected results |
| Architecture and consumer safety | Advisory agent review outside deterministic builds |

Check declarations and resolved models. Resource JavaScript executes only
in an isolated Worker. Check the launch contract and successful startup in
the supported environment. Do not infer dependencies from JavaScript or audit
its business logic as a build step. Startup is separate from ongoing host
enforcement. Consumers can use review-resource-safety before enabling a package.

Open tooling questions include how to explain a binding, trace a journal event,
list slot contributors and external recipients, preview upgrade impact and
represent incomplete evidence. Never infer ownership from a name alone.

## 15. How should active queries refresh without database polling?

**Partial.** Keep GraphQL for declarative reads. Choose runtime invalidation
plus ordinary GraphQL queries for the first iteration. Consumers declare
query-to-source dependencies and reload complete active results. Adopt the
[tag invalidation principle](https://redux-toolkit.js.org/rtk-query/usage/automated-refetching)
without Redux. A WebSocket could carry signals. Replacing HTTP or retiring
REST remains open. Client transport and upstream REST connectors are separate.

### Evidence from the current stack

- [Worker fetch](../runtime/frontend/packages/ui-runtime/src/resource-fetch.ts)
  validates query operations and forwards HTTP requests. The [feed](../examples/basic/hacker_news/ui/app.jsx)
  uses fetch, increments local revision after successful saves and refetches
  via a React effect. This path has no Apollo Client or RTK Query dependency.
  A second Worker receives no general invalidation from that local counter.
- [GraphQL execution](https://github.com/graphql/graphql-spec/blob/main/spec/Section%206%20--%20Execution.md)
  requires an event source for subscriptions. [Apollo Client](https://www.apollographql.com/docs/react/data/subscriptions)
  can receive updates and observe its cache. Neither discovers external commits
  automatically. [Hasura DDN model metadata](https://hasura.io/docs/3.0/reference/metadata-reference/models/)
  exposes pollingIntervalMs. The upstream [v3 subscription implementation](https://github.com/hasura/graphql-engine/blob/master/v3/crates/graphql/graphql-ws/src/protocol/subscribe.rs#L428-L536)
  executes NDC reads in a loop, checks response hashes and sleeps between reads.
  The hash suppresses unchanged deliveries while reads continue. The upstream
  source was inspected separately from the pinned [Compose image](../runtime/data/compose.yaml).
- The earlier [DuckDB transaction hook investigation](https://github.com/duckdb/duckdb/blob/main/src/transaction/transaction_context.cpp)
  found internal commit and rollback callbacks. No ready table subscription
  was identified in the inspected [public C API](https://github.com/duckdb/duckdb/blob/main/src/include/duckdb.h).
  The managed writer gives us a narrower integration point.

### Proposed implementation boundary for a future experiment

1. Resolve declared query dependencies using the same bindings as compilation.
   For example, the feed depends on the local read journal through read_state
   and separately on a live mount. Include collection membership so an insert
   can invalidate a result that did not previously contain the new row.
2. Follow [Form API routing](../runtime/rust/datapath-form-core/src/duckdb.rs)
   through [resolved journal destinations](../runtime/duckdb-rest/src/journal.rs)
   and the [write transaction](../runtime/duckdb-rest/src/engine.rs).
   In [Lease::append](../runtime/duckdb-rest/src/owner.rs), successful commit
   already advances a per-file cache revision. Propose queuing a signal after
   that advance, coalescing affected bound sources per batch. Do not perform
   network delivery under the writer lock. Emit nothing on rollback.
3. Bridge the internal service to authorized host listeners. Avoid exposing
   raw paths, row data, secret settings or unrelated resource activity.
   Track active queries by operation, variables and access context. Coalesce
   rapid signals and reread the entire matching result through existing Hasura.
   A broad refresh is a fallback only within the same authorized scope.
4. Register before the initial read and track invalidations during a read.
   Discard stale responses and reread if necessary. After disconnect or process
   loss, resynchronize active results. The cache revision is neither durable
   nor a delivery guarantee. Business effects need a separate resource-owned
   journal or atomic record and a recovery position.

**Open.** There is no implemented notification channel in this proposal.
External REST changes have no local commit. Define manual refresh, source push
where available and cache freshness separately. Avoid unapproved external calls
on invalidation. Handle connection changes, offline file replacement, SQLite,
imports and completed materializations separately. Current SQLite Resource Events
poll and persist instance state. Reusing them unchanged would miss the target.

A future embedded Hasura experiment could replace the interval wait with
an authorized change receiver, retaining initial execution, cancellation,
error handling and result comparison. It would also require mapping NDC plans
to sources and recovering missed signals. This is a separate investigation.
The chosen query path needs no Hasura fork or Worker subscription permission.

## 16. How long do we keep journals?

**Deferred.** Preserve history for time comparisons. A future analysis resource
could help a user identify unwanted records and request cleanup. No deletion
authority has been granted. Revisit archives, snapshots, compaction, historical
reconstruction and owner-authorized erasure before introducing cleanup.

## 17. How can UI remain framework-independent?

**Partial.** The host routes placements across Workers using messages. Framework adapters are optional in the target. Today's
[React in ResourceWorker contract](24-resource-ui.md) still applies.
The implementation uses filtered Remote DOM messages, [Shadow DOM and inheritance reset](../runtime/frontend/packages/ui-runtime/src/resource-worker-styles.ts)
and the [event bridge](../runtime/frontend/packages/ui-runtime/src/resource-worker-dom.ts)
for ordinary clicks and focus. Other framework adapters remain open.

**Decided lifecycle.** One Worker per resource serves all its slot placements.
Use React-like mount, update and unmount semantics without requiring React
in the future protocol. If filtering removes 90 of 100 placements, destroy
those 90 and unsubscribe their listeners. The other ten keep running.
A returning placement starts with fresh local state. Authors can lift state
to a surviving owner or use supported persistence subject to question 4.
Preserve normal cleanup and cancellation mechanisms across the bridge.
Unmounting does not automatically cancel every request. Late results must
never update a removed or reassigned placement. Preserve shared requests
still needed elsewhere. Test nested removal, errors and click routing.

**Open.** Experimental text input
currently sends values to the Worker. Evaluate host-owned entry or isolated
host-controlled frames for inputs. Check event and value visibility, focus,
keyboard input, accessibility, autofill and submission. Keep raw secrets out
of resource code, including at confirmation. The UX trade-off remains open.

## 18. Who launches applications and owns state?

**Decided.** Each platform has an application manager that lists installed applications
and launches the user's selection. A runtime executes exactly one application instance at
a time. This supersedes the earlier multi-project runtime proposal.

The runtime owns no persistent application state. Resources own journals,
unfinished work and recovery positions. Connections, caches, Workers and
subscriptions may disappear on shutdown. Restart from the selected root, instance settings and its
resources. Distinguish current CLI bindings, service credentials and the
legacy event ledger from the [target boundary](17-cross-platform-runtime-boundary.md#project-selection-and-state-ownership).
See the [current lifecycle](09-source-lifecycle.md).

**CLI implementation (DP-6788C, DP-B582C, following DP-02CBF).** The CLI lists
running and stopped instances exclusively through Docker Compose with
`datapath instances list --json`. Supply the root directory, versioned
store, dedicated work directory and port on each launch. The interactive CLI
prompts for missing answers. The instance name and gateway mount are optional.
Each additional application needs its own instance, work directory and port.
The [Management API](25-resource-management-api.md) replaces the current root
and reuses retained runtime data by ID.
Platform selection UIs and migration between installations remain open.

## 19. How many managed databases does an application instance have?

**Decided.** One application instance uses one physical DuckDB database in one
file. Every resource in the resolved graph can read it and join across schemas.
Each resource owns its schema. Shared storage preserves the append-only
write boundary in question 4, public contracts and Worker access checks.
Separate application instances keep separate files. The proposal to retain one database
per resource behind a common namespace is superseded.

### Managed dbt resources — DP-F2280

**Decided.** DuckDB is the default for active SQL models and CSV seeds.
A resource with either can supply data without forms, REST, a UI or a
GraphQL publication. In DP-B8F74 the shop loads its [catalog seed](../examples/shop/app/dbt/seeds/catalog.csv)
into `dp_shop` and publishes `products` for the Worker through Hasura.
The optional basket keeps its own journal in `dp_basket`.
Empty, disabled-only and UI-only packages need no database build.

The runtime supplies the project configuration, owner schema, profile and
standard journal macros in disposable builds. An optional validated
`dbt/dbt_project.yml` can set project and node options. This keeps small
packages portable and applies the same build to seed-only packages and
journals. Use dbt's bound seed inserts so file access stays disabled.
The [driver contract](duckdb-rest.md#datapath-driver) defines the details.

Remove DuckDB `storage` immediately. REST mounts move to top-level
`restMounts` without changing the connection identity or approval revision.
The compiler still emits internal database bindings for the service and Form
API. No resource can select a DuckDB filename. Preserve existing project
files and check previous ownership and migration receipts before deployment.

**Deferred by the author.** Retire SQLite and port its resources in a separate
change. Existing SQLite packages retain explicit storage, attachments,
checks and events. DP-6D874 needs atomic write validation, upload events,
PDF processing and immediate edit history. Codex also needs private sync
checkpoints committed consistently with imported rows. A package change
does not authorize migrating an installed database or restarting a tracker.

### Migration plan — DP-76570 and DP-16358 (30818b1)

The [driver contract](duckdb-rest.md) now describes a managed project file.
DP-16358 migrated the local Hacker News journal, updated the development
images and restarted the local runtime. The other SQLite resources remain on SQLite.
Offline cutover covers mapped journals into a fresh target. Retained schema
lifecycle and a public peer binding resolver remain separate work.

1. Inventory managed files, resource bindings, existing read-only sources
   and REST mounts. Define project file ownership, stable schema names and
   collision checks. Specify how immutable package data in question 12 is
   exposed without creating additional managed project databases.
2. Update the compiler, dbt deployment, shared journal macros as needed,
   service connections and locking, Form API routing, NDC and cache identity.
   Resolve destinations by schema and relation. Ensure one resource's REST
   activation or credentials cannot leak into another's queries.
3. Design an explicit offline migration. Back up originals, stage the combined
   file, validate event IDs, timestamps, order, sequence continuity, row counts
   and derived views before cutover. Rehearse interrupted migration, retry and
   recovery. Keep original files intact until verification. Account for any
   writes accepted after cutover before rollback.
4. Test equal table names in different schemas, cross-schema joins, rejected
   foreign writes, changed or absent bindings, independent projects and cache
   refresh. Deploy schema A while writing to B. If deployment still swaps the
   whole file, lock the project from snapshot through activation so no committed
   write disappears. Verify failure and rollback as well as success.
5. Run Hacker News, journal, GraphQL, REST activation and SQLite regression
   checks. Update driver documentation when implementation ships.

## 20. Can a resource itself define the application?

**Decided.** A resource defines its own direct dependencies and their version
constraints. The application is the selected root and its resolved graph.
Root is a launch role. The same resource may run independently or serve as a
dependency. The target needs no separate project manifest for composition.

A resource may contain only dependencies. Launch only the root's own UI.
If it has none, show a simple “This resource has no UI” placeholder. Never
infer a start screen, open a dependency's UI or launch a table browser as a
fallback. This applies even when exactly one dependency has a UI. A missing
UI is valid. A declared UI that fails to start is a launch error.

To extend an application, fork the resource or create a wrapper with explicit
dependencies. A wrapper that wants a landing page supplies its own UI.
The manager does not silently append unrelated packages to the graph.
Dropping a direct requirement does not remove a still-reachable dependency.
See question 9.

### Local launch implementation — DP-6788C

[Launch an application](resource-graph.md#launch-an-application) with
`--resource`, `--resource-store`, `--work-dir` and `--port`. The runtime
uses the root's transitive closure. The flat catalog and project launch
interfaces from DP-02CBF have been superseded. No project file, synthetic
wrapper or watcher determines application membership. The store resolves
each exact pin at `<id>/<version>/index.json`. Dependencies stay in place.
Validation, CLI launch, restart, development mode and Management API check
the graph before activation. Compilation processes providers before consumers.
A missing UI produces the placeholder described above.

The ten basic resources remain independent root choices. The budget declares
the uploader and separately requests its SQLite attachment. Both remain on
SQLite pending DP-6D874, which covers DuckDB journal checks, events and PDF
processing. No Worker grant follows from membership. The local Codex and
tracker instances use separate work directories with their existing SQLite
files. The earlier consolidated installation in question 19 is historical.
No managed DuckDB data was migrated in this cutover.

### Database namespace validation

Resolve the complete graph, reject incompatible versions and visit each
resolved resource once. All dependencies share the instance database.
Before deployment, check the effective database namespace claims against
each other and reserved names. Preserve the [current compiler](../runtime/data/scripts/compile_resources.py)
rules for managed schemas (dp_<resource_id>), REST mount schemas and reserved
names (project, main, temp, information_schema, pg_catalog and system).
Compare case-insensitively. Reject a collision rather than renaming either
claim. Report the conflicting name, both origins and paths from the root,
or the reserved name when applicable.

- Two paths to the same resolved catalog contribute its schema once.
- Two different mounts claiming feed and FEED conflict, even in unrelated
  branches. A mount named dp_cart conflicts with the managed cart schema.
- Two different schemas may each contain a table named items.
- A UI-less wrapper still resolves and validates the whole graph.

The former manifest for the [basic examples](../examples/basic/)
combined membership and entry selection with route prefixes, data locations
and Worker grants. The launcher ignores those settings. Separate portable
requirements from local choices. A dependency cannot grant itself access.
A compatible catalog version does not identify the user's data connection.
Two installations of the same root
must keep independent database identities, credentials and grants. Preserve
that identity when wrapping the root or changing its version. The current
project ID participates in managed storage paths. Do not silently substitute
the package ID. Questions 18 and 19 still apply to each running installation.

## 21. How should routes be resolved across dependencies?

**Implemented.** The gateway serves the root at `/` or a mount such as
`/org/news`. Assets, GraphQL and forms share that mount. Only the root
handles page paths, including paths that happen to match dependency IDs.
Adding a provider cannot change which page opens at an existing URL.
The root decides where to expose contributions through slots. Embedded
providers can render relative links within the page resource. They have
no access to page history.

## Work that can start before the lifecycle decision

These are proposed slices, not new implementation commitments.

| Scope | First observable result | Boundary |
| --- | --- | --- |
| Removal preview | Return affected branches, reachable resources, namespace conflicts and unresolved references without writes | No detachment or cleanup |
| Managed write notifications | One committed batch signals affected relations once, rollback stays silent | Internal test only, delivery and external freshness still open |

## Acceptance scenarios for the future epic

- Launch two stores sequentially. Verify separate orders, shared immutable
  versioned data and recovery of each store's pending work.
- Resolve a shared dependency once. Exclude unrelated packages. Show both
  conflicting paths. Test a renamed peer, an unrelated alias and no binding.
- Add an extension without editing the host resource. Check empty decoration,
  multiple providers, repeated placement, filtering and a late response.
- Retry after a lost payment response. Expect one charge and a visible order.
  Verify that a test clone cannot trigger a production payment.
- Use two consumers of one managed view. Commit one batch and refresh both.
  Check rollback, a slow overlapping read, lost signals, reconnect, unrelated
  queries and no periodic reads while idle. Test external freshness separately.
- Verify that resources cannot obtain secrets or export unauthorized data.
  Compare desktop and mobile execution and check who sees shared history.

These are future checks. DP-AB082 covers the shared Rust core, DP-22BAD
user isolation and DP-92D8D embedded Hasura. The earlier ARM64 iOS rlib build
at 0c023c9a did not verify end-to-end execution. Android lacked NDK clang.
The in-process GraphQL experiment still used HTTP for NDC. The current service
integration leaves mobile embedding, isolation and transactional load to verify.
