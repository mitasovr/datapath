# Hosted product development plan

Status: planned; execution has not started.

This document is the index for the hosted Datapath product plan. Tasks retain
their original priority numbers across all phase files. Execute tasks in order
unless the status log records an explicit dependency-driven exception.

## Working documents

- [Execution status, history, and handoff notes](./hosted-product-plan/00-status.md)
- [Thin vertical slice](./hosted-product-plan/06-thin-vertical-slice.md)
- [Phase 1 — Market validation and architecture](./hosted-product-plan/01-validation-and-architecture.md)
- [Phase 2 — Bank-statement data platform](./hosted-product-plan/02-multi-tenant-platform.md)
- [Phase 3 — Agent, metering, and billing](./hosted-product-plan/03-agent-metering-and-billing.md)
- [Phase 4 — Product experience and closed beta](./hosted-product-plan/04-product-and-closed-beta.md)
- [Phase 5 — Scale and public launch](./hosted-product-plan/05-scale-and-launch.md)

## Phase summary

| Phase | Tasks | Exit outcome |
| --- | --- | --- |
| 1 | 1–4 | A validated initial workflow and approved hosted architecture |
| 2 | 5–10 | Secure statement extraction, normalization, import, and visualization |
| 3 | 11–17 | Metered extraction, mapping, and insight agents with a bounded trial |
| 4 | 18–25 | A usable iOS product validated with paying design partners |
| 5 | 26–30 | Controlled scale, App Store readiness, and a public beta decision |

## Verification rules

Every task defines:

- **Expected result:** the artifact or observable capability produced;
- **Test method:** what is tested and how it is tested;
- **Success:** the evidence required to mark the task complete;
- **Failure:** conditions that prevent completion.

Automated tests are preferred for deterministic product behavior. Product
discovery, legal review, operational exercises, and commercial validation use
documented manual evidence because automated tests cannot establish their
outcomes.

No task is complete merely because code was merged. Its success criteria must
be satisfied and the evidence must be recorded in
[the status log](./hosted-product-plan/00-status.md).
