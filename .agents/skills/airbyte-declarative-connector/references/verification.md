# Verification and handoff

For each stream give the grain, stable key, version, typed fields, coverage, permission probes, method/path/query/body/headers, record extraction, transformations, component mapping, partition graph, exact requests and state transitions on first/next/terminal/resume, retry/skip policy, completeness gate, quota and request-volume bounds, migration and backfill. Label statements as API contract, runtime-verified behavior, or pending probe. Call out blockers to a lossless manifest.

Reject duplicate YAML keys; validate schema and references with the pinned runtime. Run spec, check, discover and configured read against a synthetic HTTP server on that runtime. Inspect catalog keys, fields and sync modes, wire requests (including parameter absence), exact records/types and emitted state. Builder preview or one-page success is insufficient.

| Risk | Falsifying case |
| --- | --- |
| Silent truncation | Two nonempty pages and terminal page; filtered-empty or raw-empty continuation when legal; malformed nonterminal page must fail without unsafe state. |
| Unstable order/caps | Ties across pages, concurrent change, server-clamped size, minimum saturated slice; full coverage or explicit failure. |
| Boundary drift | Fixed clock, both edges, offsets/precision, late revision, future record and final partial window; assert exact requests, fact dates and state. |
| Lost resume | Fail on page two or in one child, resume saved state, then run idle; no gaps, safe replay, no unnecessary full sweep. For export bookmarks test empty terminal page and expiry. |
| Parent loss | Multiple parents and pages, reused child IDs, zero-child parent, old child of new parent, denied child; inspect state and scheduling at realistic concurrency. |
| False success | Denied auth with HTTP 200, weak scope, valid empty account, 429 with/without valid hint, transient server error, vanished child vs systemic denial. |
| Schema and deletion | Missing/null/empty/false/zero, numeric-looking strings, tombstone, partial and empty snapshots; assert true types and no false removals. |

Where practical break a guard or paginator and show its regression test fails. If an authorized read-only provider probe is available, verify uncertain wire and visibility semantics without retaining real data. Re-run relevant cases after changing runtime, schema, or checkpoint behavior.

For mixed bootstrap/continuation protocols, trace four requests: first without state, second without state, first with saved state, second with saved state. For each list the active option providers, exact resulting URL/query/body, expected absence, and checkpoint before/after the response. Example: seed S → page token P1 → empty terminal with bookmark B1; next job starts with B1 → page token P2. The final two requests expose conflicts hidden by testing only a fresh connection. Also test catalog selection of the dependent stream alone and a failure while the independent parent has already moved ahead.

For a snapshot export, test idempotent submit, poll-to-terminal, download all chunks under one immutable job ID, then publish one complete generation. A retry that creates a new job must not reuse chunks from the earlier job. Signed download requests must not carry the API credential to the file origin. Test an expired link, corrupt final chunk, duplicate/missing manifest entries, and a verified complete zero-row generation. Keep the source read checkpoint separate from the destination commit that makes a whole snapshot visible.

When a recurring design depends on provider-specific controls, add the corresponding counterexample to acceptance. For conditional reads, return 304 on page one while page two or a child changes. For throttling, return the same status with different documented reasons and assert the different action and scope. For reports, test an empty fresh slice and an empty unready slice, a changed grouping or a nested cap, and token expiry after records have been staged. For retained events, fail bootstrap long enough to cross retention and deliver an older snapshot after a newer tombstone.

Turn every concrete failure discriminator into a wire fixture. Include a valid-looking success body with a documented denial marker, genuine authenticated emptiness without that marker, and ambiguous or unrecognized values. Assert the connection check and configured read independently, including no unsafe state or snapshot publication. Verify that matcher precedence checks the marker before success, ignore, or generic retry handling. For bounded archive enrichment, exercise a later missing ID and a partial batch after a successful listing page.
