# File pipeline delivery audit

> Historical audit of the former Banking example and publication pipeline. See [Form API](16-form-api.md) and [Testing and coverage](10-testing.md) for the current upload contract and checks.

Scope: the staged, unstaged and untracked changes reviewed under DP-8EFEB.
The main change is a reusable file ingestion workflow: detect and extract a
document, match a declared format, bind it to a source, validate a stable
contract, and publish a durable read model. The banking example consumes
`transactions/v1`. The independent inventory example tests that the pipeline
can publish a different contract without transaction-specific runtime logic.

| Change group | Observable acceptance criterion | Existing or added evidence |
| --- | --- | --- |
| Rust extraction and portable contracts | PDF and spreadsheet IR preserve typed values and locations; declared layouts produce exact rows; invalid versions, provenance and layouts fail deterministically | `datapath-extract/tests`, `datapath-data-contracts/tests` |
| Durable processing and authoring APIs | Known input publishes; unknown or ambiguous input waits for action; a stale revision cannot resume; recovery and replay preserve job identity; discovery omits file contents | `datapath-processing-core/tests`, `datapath-form-api/tests/http_api.rs`; skills document the separate discovery and authoring steps |
| Publication and reconciliation | Rejected import leaves the previous publication intact; duplicate content creates no extra rows; overlapping statements preserve real payment multiplicity; provider and subject are independent | Rust reconciliation/publication and HTTP/worker parity tests; deployed banking and inventory CSV checks |
| Banking resource | Source identity is explicit; times use the configured zone; invalid local times fail; merchant rules are applied on the read model; file history exposes safe labels | Python SQL tests against the actual resource declarations, Rust HTTP tests and exact GraphQL rows in Docker |
| Inventory resource | A non-banking contract validates and publishes through the same runtime; an invalid row prevents its valid sibling from being published | Rust generic publication test and deployed inventory CSV check |
| Declarative web UI and config | Forms submit expected fields; sort survives URL history; queue refresh recovers and late responses cannot replace selected details; the published UI revision points to a complete immutable snapshot | Frontend DOM tests, CLI declaration tests, source watcher tests and gateway snapshot acceptance |
| Packaging and delivery | A clean release archive validates away from the checkout, four Compose images are accounted for, and CI gates image publication from the tagged commit | Workflow and archive regression tests, source Docker and installed archive acceptance |

The review reproduced a broken SQL test fixture, the absent Rust release gate,
missing release images, the obsolete CLI invocation in both acceptance scripts,
a host-specific resource reference in the example manifest, and a browser file
filter that hid CSV and TSV. A two-file banking request reproduced a separate
data loss risk: an unknown first file returned HTTP 202 before the second was
processed. Banking now enforces one statement per request, including through the
UI, and rejects a multi-file request before creating any jobs. Defining a
multi-file contract requires explicit per-file outcomes, handling of mixed
new and replayed files, and an atomicity policy.

The bundled example is portable and opens its dashboard. Its relative data
directory is unchanged. The repository task journal remains served by the
repository's separate `.datapath` project.

The acceptance path verifies successful publication through nginx, Form API,
SQLite, the connector and GraphQL. It also checks the gateway forwards an
oversized file to the API's explicit size rejection. Stable-contract failure
still reports HTTP 500 as `storage_unavailable`, even for invalid user data;
the test verifies the failed queue state and absence of partial publication
without treating the error classification as a desired contract.

Before calling a public release candidate ready:

- Upgrade from an independently published previous artifact. The Rust
  integration test exercises the real SQLite migration with published CSV
  rows and an injected commit failure. The Docker browser suite exercises
  candidate activation with historical PDF rows and a candidate that fails
  migration. A previous release binary remains a separate compatibility input.
- Run the browser suite on the tagged commit. It exercises native PDF, damaged
  PDF and BIFF XLS through the web form, plus declaration activation,
  revision-checked replay and automatic processing of a different XLS file.
  Ambiguous formats are covered by the Form API integration suite.
- Review the provenance of PDF layout tokens and expected records before
  including them in a public commit or archive. The fixture scan found email
  text outside reserved example domains in the Meridian layout; matching an
  email pattern does not establish whether a fixture is safe to publish.
- Run hosted CI on the final commit and check installed images on both
  `linux/amd64` and `linux/arm64`. A local image build and archive install
  do not verify registry access, multi-platform distribution or the Homebrew
  update.

Commands and the expected split between suite and artifact checks are in
[Testing and coverage](10-testing.md).
