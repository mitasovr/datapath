---
name: author-pdf-extraction-format
description: Create or repair a reusable Datapath PDF extraction format when a supplied PDF is unknown, ambiguously matched, or fails extraction. Use for source setup and queued PDF analysis; do not use for ordinary PDF reading or summarization.
---

# Author PDF extraction format

Turn the exact PDF file supplied by the user or queue item into a tested,
declarative extraction format. Do not scan neighboring files or directories for
additional samples unless the user explicitly includes them.

Use the repository's Rust `datapath-extract` binary. The former TypeScript/npm
implementation is not a production path. Keep resource directories strictly
declarative: extraction YAML, JSON Schema, metadata, fixtures, and manifest
entries are allowed; scripts and test runners are not.

## Authoring workflow

Retain the instance, bound project path, and endpoint selected by source
onboarding. When invoked directly for a runtime source, resolve them through
`datapath instances list --json` and `datapath status --instance <name> --json`.
Use the sole running instance unless a target is already selected; with several
running instances and no selection, ask the user before editing declarations.
With none running or inconclusive status, do not guess a project from cwd or
start an instance implicitly. Use only the selected project's compiled format
registry and registered resource paths. Explicit offline authoring may instead
use a project/resource path supplied by the user.

1. Inspect the PDF with `datapath-extract inspect <pdf>`. Preserve observation
   ids and normalized layout evidence; do not copy sensitive document text into
   logs, task descriptions, or debug artifacts.
2. Check the compiled format registry before authoring a new format. If matching
   is unambiguous, replay its fixtures and diagnose the existing format instead.
   Never resolve equal candidates by registration order.
3. For an unknown or broken format, create or repair:
   - a versioned `format.yaml` describing matching, layout, records, output,
     evidence, and quality rules;
   - the output Draft 2020-12 JSON Schema;
   - metadata recording format status, runtime/provider identities and versions,
     content hash, and minimum accepted quality;
   - at least one representative Layout IR fixture produced by `inspect` from
     the supplied PDF, redacted or replaced with synthetic values while
     preserving the structural headers and geometry needed by the test, plus
     its expected JSON projection.
4. Run `validate`, `extract`, and `explain`. Use `render-debug` when layout
   diagnosis is needed; its overlay must contain observation ids and geometry,
   not document text. Use `compare` for each golden result.
5. Register the declaration in the resource's `extractionFormats` entry with
   `id`, `file`, `schema`, `metadata`, and `fixtures`. Compile the resource and
   run `datapath-extract test <compiled-registry.json>` so fixture replay uses
   the same registry that production loads. Keep the original uploaded PDF in
   source storage/queue according to its retention policy; the portable registry
   fixture is a redacted normalized Layout IR, not a second copy of user
   content. Replay the unchanged original from durable source storage as a
   separate acceptance check.
6. Publish the format as active only after schema validation, all fixture
   comparisons, registry replay, and the declared minimum quality pass. A later
   file of the same format must then match and extract without an agent.

Keep `unknown_format`, `ambiguous_format`, `low_quality`, and `invalid_output`
reviewable. Do not partially activate a format or silently select a candidate.
Ask the user only about material semantic ambiguity that cannot be established
from the file and its evidence.

This skill ends at reusable PDF-to-table extraction. Semantic table-role
matching, staging SQL, stable-contract mapping, deduplication, and publication
belong to the source-setup workflow and its declarations; do not duplicate them
inside the extraction DSL.
