# Thin vertical slice — bank statement analysis

Status: workflow defined; customer segment and willingness to pay remain to be
validated in Task 1.

## User outcome

A user uploads a bank statement, receives a correctly normalized transaction
dataset, opens a ready-made resource with useful charts and tables, and can run
one included AI analysis that explains notable patterns and proposes relevant
next steps.

The product clearly states that further hosted analysis requires a subscription,
while the same capabilities remain available without a Datapath cloud
subscription when the user operates their own runtime and MCP connection.

## End-to-end flow

```text
iOS file upload or Share Extension
  → secure file storage and table detection
  → deterministic extraction of existing strict tables
  → datapath-extract skill writes an extraction DSL when no strict table exists
  → deterministic execution of the extraction DSL
  → fail with a request for another file when no table can be obtained
  → agent identifies transaction-history tables and maps their columns
  → user confirmation when mapping confidence is insufficient
  → normalized transactions in PostgreSQL
  → ready-made Datapath financial resource
  → charts, tables, and deterministic findings
  → one bounded AI insight run
  → relevant next-step recommendations
  → subscription or self-hosted runtime + MCP
```

## Deterministic orchestration contract

The server owns an explicit persisted state machine. The agent never decides
which workflow step runs next and cannot skip validation or import gates.

```text
received
  → scanning
  → detecting_tables
      → tables_found
      → authoring_extraction_dsl → validating_dsl → executing_dsl
      → no_tables
  → selecting_transaction_tables
  → mapping_columns
      → needs_user_confirmation
      → validating_mapping
  → reconciling
  → importing
  → resource_ready
  → insight_available
  → insight_completed
```

Every transition has validated inputs, a durable result, an idempotency key,
bounded retries, timeout and cancellation behavior, and a defined failure state.
Agent outputs are treated as untrusted structured proposals:

- the extraction agent may propose only an extraction DSL;
- the mapping agent may propose only table selection and column mappings;
- server-side validators decide whether a proposal can advance automatically;
- uncertain mapping requires explicit user confirmation;
- a no-table result terminates processing and requests another file;
- only validated canonical rows can reach PostgreSQL and the supplied resource.

## Canonical transaction fields

The minimum normalized schema is:

```text
transaction_date
description
amount
currency
source_row_number
```

Optional fields may include booking date, value date, debit, credit, balance,
category, counterparty, account identifier, and original row payload. The import
must preserve source lineage so every normalized transaction can be traced to
the uploaded file and source row.

## Minimum implementation tasks

### VS-1. Define fixtures and expected normalized data

**Build:** Create sanitized statement fixtures covering CSV, XLSX, a PDF with a
strict table, an image or PDF that requires a `datapath-extract` DSL, a file with
multiple tables, and a file from which no useful table can be obtained. Store the
expected extracted tables, selected transaction-history tables, canonical
transactions, and dashboard totals.

**Test:** Compare extraction and normalization output with the checked-in golden
datasets, including dates, decimal separators, signs, currency, descriptions,
duplicate rows, and totals.

**Success:** Every fixture has an unambiguous expected result and all normalized
totals reconcile with the source statement.

**Failure:** Success depends only on visual plausibility, source rows cannot be
traced, or debit and credit signs remain ambiguous.

### VS-2. Implement secure upload, sharing, and file lifecycle

**Build:** Accept one supported file from the in-app picker or the iOS Share
Extension using an authenticated, short-lived upload authorization. Both entry
points create the same durable import workflow. Store the original file in
tenant-scoped object storage with size, type, checksum, malware-scan status,
retention, and deletion metadata.

**Test:** Exercise valid and invalid file types, MIME mismatch, oversized and
empty files, duplicate upload, corrupted content, malicious filename, malware
fixture, interrupted upload, cross-tenant retrieval, expiration, and deletion.
Run iOS UI tests for the file picker and sharing a file from Files and one other
host application, including cold launch and an unauthenticated recipient state.

**Success:** Only allowed files reach processing; duplicates are idempotent;
another tenant cannot discover or retrieve the object; expired and deleted files
become inaccessible according to policy.

**Failure:** The client controls a storage path, unsafe content reaches parsing,
or uploaded financial data appears in logs or public URLs.

### VS-3. Obtain candidate tables through a deterministic workflow

**Build:** Classify the file using verified content and structure, not its name.
First detect and extract strict tables with deterministic format-specific tools.
If no usable strict table exists, invoke the skill supplied by
`datapath-extract`. The agent uses that skill to author a versioned extraction
DSL for the document; the system validates the DSL and executes it
deterministically to produce candidate tables with row and source provenance.

If neither direct extraction nor a valid DSL produces any table, stop the
workflow, explain that no tabular data could be extracted, and ask the user to
upload another file. Do not continue to transaction mapping or consume the
included insight run.

**Test:** Unit-test routing with misleading extensions and MIME types. Run every
fixture through table detection. Verify direct extraction for strict tables,
DSL authoring and repeatable DSL execution for images and irregular documents,
DSL validation failures, agent time and cost limits, prompt injection embedded
in the document, and the explicit no-table terminal state.

**Success:** Existing strict tables use deterministic extraction; documents
without strict tables use a validated versioned DSL whose repeated execution
produces the same candidate tables; unsupported files stop with a clear request
for another file and preserve diagnostic provenance.

**Failure:** The agent directly emits unrepeatable transaction rows instead of a
DSL, invalid DSL reaches execution, document content changes system policy,
tables are invented, or a no-table file proceeds to mapping.

### VS-4. Identify transaction tables and map their columns

**Build:** The second agent-assisted boundary receives the candidate table
schemas, inferred types, representative samples, extraction warnings, and safe
summary statistics. It first identifies which tables represent transaction
history and excludes summaries, account metadata, balances, legends, and other
unrelated tables. For selected tables it proposes mappings for date,
description, amount or debit/credit, currency, and optional fields with
per-table and per-field confidence and explanations. The server validates the
proposal before use.

**Test:** Run golden selection and mapping cases with one and multiple tables,
summary tables, account metadata, different languages, header names, column
orders, debit/credit layouts, amount signs, date formats, decimal separators,
missing currency, and irrelevant columns. Add adversarial cell values that look
like instructions. Mutate headers and sample values in property-based tests.

**Success:** Transaction-history tables are selected correctly; required fields
map correctly above the accepted confidence threshold; unsafe or ambiguous table
selection or mapping requires user confirmation; cell content cannot change
agent instructions; decisions are versioned and reproducible.

**Failure:** A summary table is treated as transaction history, a confident
mapping reverses debit and credit, prompt injection affects behavior, or
low-confidence output is imported automatically.

### VS-5. Add mapping confirmation and reconciliation

**Build:** Show candidate table selection, the proposed mapping, and a safe
transaction preview when the agent cannot establish sufficient confidence.
Allow the user to select or deselect tables and map required columns. Require
confirmation before import. Reconcile row count, opening and closing balances
when present, and debit/credit totals.

**Test:** UI and API tests cover accepted mapping, corrected mapping, rejected
mapping, missing required fields, inconsistent balances, partial extraction, and
restarting the application during confirmation.

**Success:** No ambiguous dataset is imported without confirmation; corrections
are persisted; reconciliation warnings are visible and traceable to source rows.

**Failure:** The user cannot correct a mapping, warnings are hidden, or an invalid
dataset is silently accepted.

### VS-6. Import normalized transactions into PostgreSQL

**Build:** Store imports, source files, mapping versions, transactions, and row
lineage in tenant-isolated PostgreSQL tables. Use a stable import idempotency key
and transactional promotion from staging to active data.

**Test:** Integration-test successful import, duplicate request, process crash,
invalid row, retry, replacement, deletion, and simultaneous imports from two
tenants. Run Row-Level Security and cross-tenant tests.

**Success:** A valid import becomes visible atomically; retries do not duplicate
transactions; failed imports leave no partial active dataset; every row retains
source lineage; tenant isolation holds in the database and API.

**Failure:** Partial data becomes active, retries duplicate transactions, or a
tenant can read another tenant's imports or aggregates.

### VS-7. Provide the ready-made financial resource

**Build:** Create one reusable Datapath resource over the canonical transaction
schema. It displays, at minimum, cash flow over time, income versus spending,
largest transactions, recurring counterparties or descriptions, category or
description breakdown where available, and a filterable transaction table.
Deterministic calculations must be separated from AI commentary.

**Test:** Validate the resource through the Datapath CLI. Run GraphQL and UI
integration tests against golden datasets, verify totals and filters, and render
visual regression snapshots for loading, success, empty, and error states.

**Success:** All displayed totals reconcile with canonical transactions; charts
and tables render from a new valid import without per-user code generation; the
resource exposes no cross-tenant data.

**Failure:** Financial totals differ from imported data, an agent must generate a
new dashboard for every user, or the UI cannot explain incomplete data.

### VS-8. Generate deterministic initial findings

**Build:** Calculate useful findings without a model where possible: largest
income and expense, spending changes by period, recurring transactions, unusual
amounts, balance trend when available, and data-quality warnings. Only applicable
findings are shown.

**Test:** Unit-test every finding against positive, negative, boundary, sparse,
and contradictory fixtures. Verify that missing fields disable the relevant
finding rather than producing a guess.

**Success:** Findings are reproducible, cite the transactions or aggregates that
support them, and never claim unsupported financial advice.

**Failure:** Findings change without input changes, hallucinate unavailable
context, or present a data-quality problem as a financial conclusion.

### VS-9. Run one included AI insight analysis

**Build:** Allow one bounded insight run after a successful import. Construct a
prompt from a minimized, structured summary plus only the transaction details
needed for the question. Ask the model to identify notable patterns, explain its
evidence, state uncertainty, and select relevant next actions from an allowed
catalog.

The allowed next actions initially include:

```text
analyze one spending area in more detail
compare another period or statement
upload another account or related dataset
improve transaction categorization
investigate recurring charges
continue with a hosted subscription
continue with a self-hosted runtime and MCP
```

**Test:** Run deterministic rubric evaluation over fixture families, prompt
injection cases, sparse data, conflicting evidence, large statements, and
unsupported requests. Verify data minimization, step and token ceilings, evidence
references, and action-catalog enforcement. Review a sample manually for utility.

**Success:** One free run completes within its hard cost ceiling, conclusions are
supported by passed data, uncertainty is explicit, and recommended next actions
are relevant and drawn only from the allowed catalog.

**Failure:** The model invents facts, sends the entire raw document without need,
gives prohibited financial advice, exceeds the ceiling, or fabricates product
capabilities.

### VS-10. Implement the free boundary and honest continuation

**Build:** Grant enough trial allowance for extraction, mapping, import, resource
creation, deterministic findings, and exactly one AI insight run. After that run,
show its result first and then present context-specific next actions. Hosted
actions that require more agent usage lead to subscription. A separate option
explains how to continue without a hosted subscription using the user's own
runtime and MCP.

**Test:** Exercise normal completion, expensive extraction, failed extraction,
retry, cancelled insight, duplicate request, exhausted global trial budget,
subscription conversion, and self-hosted selection. Verify that failures do not
consume allowance contrary to the documented policy and retries cannot create
multiple free successful insight runs.

**Success:** Every eligible user can reach the dashboard and one useful insight
within the trial budget; additional hosted analysis is blocked consistently;
self-hosting is visible and accurately described; no result is hidden before the
paywall.

**Failure:** The trial ends before meaningful value, a user can repeat free runs
indefinitely, payment is demanded before the promised result, or self-hosting is
obscured or misrepresented.

### VS-11. Implement the minimum iOS experience

**Build:** Provide sign-in, privacy explanation, file selection and upload, Share
Extension intake, processing progress, the explicit no-table result, table and
column mapping confirmation when required, import warnings, financial resource
display, one insight action, insight result, recommended next steps, subscription
entry, self-hosted information, retry, cancel, and resume.

**Test:** iOS unit and UI tests cover each supported fixture and every processing
state, backgrounding, relaunch, network interruption, cancellation, expired
upload, ambiguous mapping, failed import, exhausted allowance, and larger text
and accessibility settings.

**Success:** A user completes the entire flow from a clean install without a web
or terminal workaround; relaunch restores authoritative state; errors identify a
safe recovery action; sensitive document content is not exposed in notifications
or logs.

**Failure:** A required step exists only in developer tooling, closing the app
loses progress, or a user cannot understand or correct the imported data.

### VS-12. Add the minimum backend task, cost, and privacy controls

**Build:** Persist extraction, mapping, import, and insight task states with
idempotency and resume. Use an append-only trial ledger, reservations, per-step
and global ceilings, cancellation, retention and deletion jobs, correlated
metrics, audit metadata, and content-redacted logs.

**Test:** Inject process failure at every transition; duplicate callbacks and
requests; race concurrent starts; cancel expensive extraction; rebuild balances;
delete an import and original file; scan storage and telemetry for seeded canary
content; attempt cross-tenant task access.

**Success:** Tasks converge after restart, effects occur once, budgets cannot be
oversubscribed, deletion covers source and derived data according to policy, and
routine observability contains no statement content.

**Failure:** A crash requires database editing, retries duplicate cost or data,
deleted statements remain normally accessible, or financial content enters logs.

### VS-13. Run the deployed end-to-end acceptance suite

**Build:** Automate the complete deployed path for every fixture class, using a
fake model in routine CI and controlled live-model acceptance runs before a
release.

**Test sequence:**

1. Authenticate as a test tenant and upload the fixture.
2. Verify the selected extraction path and provenance.
3. Verify mapping or mapping confirmation.
4. Verify normalized rows and reconciliation totals.
5. Open the financial resource and verify charts and tables.
6. Run the included insight and evaluate it against the rubric.
7. Verify relevant next actions and the hosted/self-hosted continuation choices.
8. Reconnect and verify durable task and result state.
9. Verify ledger reservation and settlement.
10. Attempt access from a second tenant.
11. Delete the import and verify the retention policy.

**Success:** Every supported fixture completes within declared time and cost;
golden totals match; insight quality passes the rubric; the second tenant obtains
no information; and the environment can repeat the run from a clean state.

**Failure:** Any unsupported manual step is required, totals do not reconcile,
the insight is ungrounded, trial cost is unbounded, or tenant and deletion tests
fail.

## Implementation order

```text
VS-1 fixtures and canonical schema
  → VS-2 upload
  → VS-3 extraction routing
  → VS-4 mapping
  → VS-5 confirmation and reconciliation
  → VS-6 PostgreSQL import
  → VS-7 ready-made resource
  → VS-8 deterministic findings
  → VS-12 task, cost, and privacy foundation
  → VS-9 one insight run
  → VS-10 free boundary and continuation
  → VS-11 iOS experience
  → VS-13 acceptance suite
```

## Minimum deployed architecture

```text
iOS
  → hosted API and task service
      → tenant-scoped object storage
      → strict-table detectors and deterministic parsers
      → datapath-extract skill and validated extraction DSL
      → transaction-table selection and column-mapping agent
      → application PostgreSQL
      → Hasura and ready-made Datapath resource
      → bounded insight agent
```

Steampipe, a Steampipe shard registry, a query router for external live APIs,
ClickHouse, and Kubernetes are not required for this first slice. They remain in
the broader plan for later connected-source workflows.

## Explicit exclusions

- Multiple statement resource templates.
- Automatic payments or financial actions.
- Financial, tax, investment, or legal advice.
- Open-ended free chat.
- More than one included AI insight run.
- Production-scale recurring transaction classification.
- RevenueCat during the earliest internal prototype.
- Multiple Steampipe shards, ClickHouse, and Kubernetes.

## Slice completion gate

Mark the slice verified only when:

- VS-1 through VS-13 satisfy their success criteria;
- strict-table, extraction-DSL, multiple-table, and no-table fixtures pass;
- normalized totals reconcile with the source statements;
- the ready-made resource renders correctly from a new import;
- one included insight passes grounding, utility, privacy, and cost checks;
- the hosted subscription and self-hosted continuation choices are accurate;
- negative tenant and deletion tests pass;
- evidence and lessons are recorded in `00-status.md`.
