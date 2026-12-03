# File source and stable contract audit

> Historical audit of the earlier file pipeline. See [Form API](16-form-api.md) for the current upload contract.

November 5, 2026. Audit task DP-165DE, related to DP-CA2FC.

## Scope and findings

The audited tree implemented much of the infrastructure and a working vertical slice for one bank's XLS format. A common file entry point, PDF-to-contract processing, publication and deduplication semantics, the complete UI, and end-to-end acceptance across formats remained open. The audit used reconstructed requirements and the task descriptions on the running local instance. The 140 changed or new files, 30,817 additions, and 556 deletions included fixtures, schemas, and UI declarations.

| Requirement | Finding at the time of the audit |
| --- | --- |
| Sample-driven setup | Declarations and authoring guidance existed. One XLS setup was replayed automatically for 142 rows. Reuse across classes remained unverified. |
| Separate file, table, and contract layers | ExtractedDataset, semantic registration, table roles, cardinality, stable contracts, mappings, schemas, and SQL assertions were implemented. |
| Shared storage | The banking resource used banking.sqlite across source, transaction, and merchant-rule pages. |
| Common file entry point | XLS and XLSX worked, and basic native-text PDF was supported. CSV and TSV parsers existed outside the common dispatch. |
| Rust extractor | In-process crate, CLI, Layout IR, and golden fixtures existed. Standalone distribution and the mobile boundary remained open. |
| Deterministic matching | Extraction and semantic registries handled zero, one, or multiple matches and reported ambiguity. |
| Agent setup | Authoring and discovery skills, context API, and guarded resume existed. General class selection was agent-driven and publication targeted transactions/v1. |
| Publication and deduplication | One SQL staging-to-view chain existed. Cross-bank and cross-format behavior had yet to be demonstrated. Rust and SQL used different reconciliation logic. |
| Synchronous forms and durable queue | Queue, artifacts, lease and recovery, replay, and source instances existed. The worker resumed without contract registries. |
| UI and acceptance | The source UI uploaded XLS and XLSX and showed history and transactions. Queue UI, evidence, diagnostics, renaming, broader XLS/PDF acceptance, and mobile acceptance remained open. |

## Design changes

1. Computed views replaced materialized publication. Mapping changes could apply to previous raw imports without replay. Receipts recorded validation at processing time, while results could change with the view definition.
2. Durable source instances resolved provider and subject and retained the upload context.
3. XLS extraction used declarative `records.ignoreWhen` for preamble rows.
4. The banking example introduced merchant parsing, source keys derived from details, LIKE rules, inline editing, and rule history.
5. The shared UI gained composable tables, URL-backed sorting, inline forms, snapshots, and faster application of UI changes.
6. Read-only attention, sanitized context, revision guards, and explicit runtime selection reduced the risk of acting on the wrong source. Mobile work was deferred and PDF support covered basic native text.

## Reproduced limitations

- `transactions_stable` read eligible raw imports through `icard_transactions` without a completion gate. An in-memory SQLite fixture with `currency=INVALID` became visible before validation. The atomic Rust publisher existed outside the active Form API path.
- Rust normalized time, amount, and text for fingerprints and used provider, subject, and source ID during reconciliation. SQL used concatenated keys and window functions. A synthetic example with matching bank reference, time, amount, and owner but differing merchant text produced two SQL rows.
- `extract_file` dispatched XLS, XLSX, and PDF. Separate CSV/TSV parsing tests did not cover common entry-point acceptance.
- For PDF, `pipeline_extraction_from_parsed` returned `NeedsAgent` and a placeholder dataset. The audit found no bridge from selected PDF DSL records to the semantic dataset consumed by matching. Known PDF acceptance tested extraction and storage. Complex fonts, geometry, and OCR remained open.
- `bulgarian-statement-transactions-v1.sql` used a fixed UTC+02:00 offset. July dates in Europe/Sofia require UTC+03:00. The synthetic check reproduced the effect on `occurred_at` and fingerprints.
- The registry supported several contracts, while `publish_active_mapping` accepted only `transactions/v1` and deserialized into `TransactionV1`.

## Follow-up priorities at the time

1. Establish one publication boundary for view mode, unify reconciliation, address time zones and CSV/TSV dispatch, and pass semantic datasets and contract registries through PDF and worker paths.
2. Complete DP-DF61C for queue state, evidence, history, diagnostics, and source editing.
3. Complete DP-72CB7 using different overlapping statements, multiple formats, providers and owners, and verify recovery and the UI. Track mobile bindings, PDF/OCR, and extractor distribution separately.

DP-CA2FC, DP-F11B9, and DP-72CB7 were in progress. DP-DF61C had partial coverage from other work. The audit left existing status events intact.

## Historical verification

- Frontend tests passed with 177 tests in 23 files.
- `datapath validate --project examples/ui-vega --json` checked 71 files with zero errors and warnings.
- Synthetic SQLite probes reproduced the time-zone, publication, and deduplication findings.
- `git diff --check HEAD` reported four trailing blank lines in existing Cargo and grouped-row fixture changes.
- The local instance was healthy. Live upload evidence came from DP-C9C3F and DP-376C2. The audit used existing executable checks and made no new imports.
