---
name: build-extraction-format
description: Build, validate, and maintain a datapath-extract DSL format for an explicitly supplied PDF or other supported document. Use from the Datapath repository when a new document family must become a deterministic extraction source.
---

# Build a Datapath extraction format

Use `/Users/roman/projects/datapath-extract` as the extraction-engine checkout. The Datapath repository consumes the resulting deterministic interface; do not copy extraction runtime code into Datapath.

When this work is initiated from the Datapath repository, first follow
`/Users/roman/projects/datapath/docs/15-project-task-tracker.md`. Persist the
selected task as `in_progress` before implementation, and persist its final
state and verification source before reporting completion.

Before acting, read the extraction checkout's current `docs/dsl-v0.md`, `docs/architecture.md`, and focused skills under `skills/`. Treat that checkout as authoritative for the DSL, CLI, fixtures, and quality gates.

## Input isolation

Treat only paths explicitly supplied by the user as inputs.

- Do not list, search, glob, or inspect an input document's parent directory.
- Do not infer related inputs from matching basenames, extensions, timestamps, or proximity.
- Do not read sidecars, OCR output, CSV, images, previously generated Layout IR, or detected-table JSON unless the user explicitly names each file.
- Accept a generated artifact only when the current run produced it from the explicit source through a known datapath-extract command or provider.
- If the raw input type is unsupported, report the missing capability. Never substitute another file to make a fixture pass.

## Create a format

Work in `/Users/roman/projects/datapath-extract` and create a versioned example under `examples/<format-id>/` containing:

- `format.yaml`;
- `schema.json`;
- a Layout IR or Table IR fixture;
- human-verifiable `expected.json`;
- `project.json` with quality gates.

Infer the record model from the source. One output record must represent one real entity even when it spans multiple physical rows.

1. Inspect native structure and coordinates, then render pages for visual verification. Use OCR only when the runtime supports it and native observations are absent or conflicting.
2. Define the output JSON Schema from fields actually present. Do not invent missing values.
3. Follow TDD: create a failing fixture or engine test, observe the failure, implement the smallest DSL or runtime change, and rerun it.
4. Prefer anchors, relative regions, local headers, adaptive columns, baseline clustering, and logical grouping over fixed coordinates. Preserve page boundaries and reject unconsumed content.
5. Change the DSL first. Change the provider or runtime only when a failing engine test demonstrates a missing capability.
6. Exercise the public raw-file path with `validate`, `inspect`, `run-file`, `explain`, `render-debug`, and `test` as applicable.
7. Add another document variant only when the user explicitly supplies or authorizes its exact path.
8. Do not weaken quality gates, rewrite gold output to match a defect, or consult expected output during production extraction.
9. Run `COREPACK_ENABLE_STRICT=0 pnpm check` plus real-input provider and CLI tests. Commit extraction-engine changes in the extraction repository.

## Connect it to Datapath

When the user also requests Datapath integration, return to `/Users/roman/projects/datapath` after the extractor passes its gates. Read `skills/datapath-runtime/SKILL.md` and add the smallest file-defined Datapath resource that invokes the supported datapath-extract interface. Keep format authoring and extraction-engine implementation in the extraction repository; keep Datapath resource declarations and dataflow wiring in the main repository.

Do not modify Datapath runtime internals merely to compensate for an extraction defect. Validate the Datapath project and verify the requested interface end to end.

## Completion

Report separately:

- extraction-repository files, tests, quality metrics, limitations, and commit;
- Datapath resource files, validation/runtime verification, and commit when integration was requested.

Keep repository content in English and converse in the user's language.
Do not report Datapath project work as complete until the tracker update required
above succeeds.
