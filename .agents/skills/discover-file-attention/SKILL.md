---
name: discover-file-attention
description: Check the configured Datapath processing queue for files in needs_agent or needs_input and offer a separate source-configuration task without reading file contents or changing queue state. Use for the repository session-start attention check or when the user asks about pending unknown files; do not perform source authoring itself.
---

# Discover file attention

Perform one non-blocking, read-only attention check. This skill discovers work;
it never claims a job, reads the uploaded file, authors declarations, changes a
domain stage, or creates another chat without the user's explicit request.

Discover instances with `datapath instances list --json`, then run
`datapath status --instance <name> --json` for the selected instance. Preserve an
explicit/current task selection. Without one, a routine background check may
read the safe attention summaries of each running healthy instance; do not ask
a target-selection question or interrupt the current task just for discovery.
Attach instance name, bound project path, and endpoint to each offered item.
When the user authorizes processing, retain an unambiguous selected item context
or ask which instance to change if several remain possible. Never merge job
identities across endpoints or infer the target project from cwd. Treat discovery
failure as unavailable, not as zero instances.

Treat `unknown`, `degraded`, an unreachable
configured endpoint, and a response error as unavailable—not as an empty queue.
Do not start, stop, restart, or repair the runtime as part of discovery.

When the configured runtime is healthy, GET
`/api/processing/attention`. Consume only the returned safe summary fields:
`jobId`, `resourceId`, `mediaType`, `stage`, optional `diagnosticCode`,
`createdAt`, `updatedAt`, and `revision`. Do not fetch the original filename,
path, hash, source values, extracted tables, evidence, or document text.

## Offer work

- An empty `items` array needs no user-visible message.
- Group all current items into one compact offer; never emit one interruption
  per file.
- Describe `needs_agent` as requiring source configuration and `needs_input` as
  waiting for user clarification. Show opaque job id, resource, media type, and
  safe diagnostic code only.
- Do not interrupt or delay the user's current task. Make the offer as a
  separate optional follow-up after meaningful current-task progress.
- Within one session, remember offered `(jobId, revision)` pairs and suppress
  unchanged repeats. A changed revision or a new job may be offered again.
- If status or the endpoint is unavailable, mention it only when queue state was
  explicitly requested; the routine session-start check stays quiet.

If the user chooses an item and explicitly asks to proceed, prepare a handoff
containing its instance name, project path, endpoint, exact `jobId`, `resourceId`,
`mediaType`, `stage`, and `revision`,
then invoke `$configure-file-source` in the user-authorized task/chat. That skill
may resolve the protected file and source/import context through supported
runtime APIs. Do not put sensitive context into the chat title or discovery
message.

The attention endpoint is a snapshot, not a lease. Recheck the selected
`jobId` and revision when source configuration begins; if it changed or no
longer needs attention, report the current state instead of processing stale
work.
