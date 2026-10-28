# Phase 2 — Bank-statement data platform

## Exit criterion

An authenticated tenant can securely upload a supported bank statement, obtain
a validated canonical transaction dataset in PostgreSQL, and open the reusable
financial resource without exposing data to another tenant.

## 5. Implement organizations, users, authentication, and authorization

### Expected result

Users can sign in, belong to an organization, and access only that organization's
uploads, imports, transactions, resources, and tasks. Revocation affects new
requests immediately.

### Test method

Automated API integration tests cover valid, expired, malformed, and replayed
credentials, membership lifecycle, object enumeration, and cross-tenant access.
UI tests cover the supported sign-in journey.

### Success

Valid flows work, invalid credentials receive stable non-revealing errors, and
changing client-provided identifiers never changes the authorized tenant.

### Failure

Authentication remains valid after revocation, or any protected object can be
read or modified through a foreign identifier.

## 6. Implement the shared application PostgreSQL schema and tenant isolation

### Expected result

Migration-managed schemas store organizations, memberships, uploads, extraction
runs, mapping versions, imports, canonical transactions, source lineage, tasks,
subscriptions, quota entries, and audit metadata. Tenant ownership is enforced
through every relationship and appropriate Row-Level Security policies.

### Test method

- Run migrations from an empty database and supported prior-version fixtures.
- Test every tenant table with two tenants, normal services, privileged services,
  revoked users, and deliberately incorrect tenant IDs.
- Test concurrent import promotion and unique constraints.
- Inspect query plans for dashboard and transaction-table access patterns.

### Success

Cross-tenant reads and writes fail at application and database layers; migrations
are repeatable; transaction lineage is complete; critical queries use bounded
indexed plans.

### Failure

Tenant data is accessible by changing an identifier, a migration loses data, or
active datasets can reference another tenant's upload or mapping.

## 7. Implement secure statement upload and file lifecycle

### Expected result

iOS uploads supported statement files through short-lived authorization into
tenant-scoped object storage. The system records checksum, verified content
type, size, scan state, retention, processing state, and deletion state.

### Test method

Automated tests cover valid CSV/XLSX/PDF, MIME mismatch, oversized and empty
files, duplicate and interrupted upload, malicious names, malware fixtures,
cross-tenant retrieval, expiration, and deletion. Canary financial values are
searched in logs and traces.

### Success

Only allowed scanned files enter processing; retries are idempotent; storage is
not publicly addressable; tenant isolation, expiration, and deletion hold; no
statement content appears in routine telemetry.

### Failure

The client controls storage paths, unsafe content reaches extraction, a file is
publicly accessible, or another tenant can discover its metadata.

## 8. Implement statement extraction orchestration

### 8.1 Strict-table detection and extraction

**Expected result:** The workflow detects existing strict tables and extracts
them with deterministic format-specific tools. It records tool versions,
warnings, table boundaries, source coordinates or row identity, and provenance.

**Test method:** Golden fixtures cover separators, encodings, multiple sheets,
merged cells, strict PDF tables, repeated headers, page breaks, images without
tables, and misleading file extensions. Identical input is processed repeatedly.

**Success:** Existing strict tables produce stable candidate tables with source
provenance; files without strict tables route to the DSL authoring step; corrupt
or unsupported content fails explicitly.

**Failure:** Parse errors silently drop rows, provenance is lost, or a file is
declared tabular based only on its extension.

### 8.2 `datapath-extract` DSL authoring and execution

**Expected result:** When no strict table exists, an agent uses the skill shipped
by `datapath-extract` to author a versioned extraction DSL. The system validates
the DSL and executes it deterministically to obtain candidate tables. If no
method yields a table, the workflow stops and asks the user for another file.

**Test method:** Test scanned images, irregular PDFs, multilingual and adversarial
documents; validate accepted and rejected DSL programs; execute the same DSL
repeatedly; run prompt-injection cases; and verify the explicit no-table state.

**Success:** DSL execution produces the expected repeatable candidate tables
within cost and time limits, or terminates clearly with no table and no import.

**Failure:** The agent emits final rows without a reproducible DSL, invalid DSL
executes, document text changes policy, or an empty result advances to mapping.

## 9. Implement agent-assisted transaction mapping and import

### 9.1 Transaction-table selection, column mapping, and confirmation

**Expected result:** An agent selects which candidate tables contain transaction
history and maps their columns to transaction date, description, amount or
debit/credit, currency, and optional fields. Every table selection and mapping
has confidence and explanation; server validation and user confirmation handle
ambiguity.

**Test method:** Golden and property-based tests vary multiple candidate tables,
summary and metadata tables, languages, headers, order, dates, signs, decimal
separators, debit/credit layouts, missing currency, irrelevant fields, and
instruction-like cell values. UI tests cover table selection, correction,
rejection, and resume.

**Success:** Transaction-history tables and high-confidence mappings are correct;
unsafe or ambiguous cases wait for confirmation; corrections persist; statement
content cannot alter agent instructions.

**Failure:** Debit and credit are reversed, low-confidence data imports
automatically, or users cannot correct a proposal.

### 9.2 Reconciliation and transactional import

**Expected result:** The system validates row count, totals, and balances when
available, then promotes staged canonical transactions atomically using an
idempotency key while preserving source lineage.

**Test method:** Test valid import, duplicate request, invalid row, inconsistent
balance, process crash, retry, replacement, deletion, and simultaneous imports
from two tenants.

**Success:** Valid data becomes active atomically; retries do not duplicate rows;
failed imports expose no partial active dataset; warnings remain visible and
traceable.

**Failure:** Partial data becomes active, totals silently disagree with the
statement, or a retry creates duplicate transactions.

## 10. Implement the ready-made financial resource

### Expected result

One reusable Datapath resource renders cash flow over time, income versus
spending, largest transactions, recurring descriptions or counterparties,
available breakdowns, data-quality warnings, deterministic findings, and a
filterable transaction table over the canonical schema.

### Test method

- Validate the resource with the Datapath CLI.
- Run GraphQL and UI tests against golden datasets and verify every aggregate.
- Unit-test deterministic findings with positive, negative, boundary, sparse,
  and contradictory fixtures.
- Render visual regression snapshots for loading, success, empty, warning, and
  error states.

### Success

All displayed totals reconcile with canonical transactions; a new valid import
works without per-user dashboard generation; findings cite supporting data;
missing fields disable only the affected analysis.

### Failure

Displayed totals differ from imported data, AI commentary is required for basic
calculations, or the resource exposes another tenant's rows or aggregates.
