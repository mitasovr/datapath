---
name: airbyte-declarative-connector
description: Design, implement, or review declarative Airbyte HTTP API source connectors. Use for prose designs and YAML involving pagination, incremental state, nested streams, snapshot completeness, schema, or rate limits.
---

# Design a declarative Airbyte source

Treat the connector as a replayable collection protocol. A successful request or schema validation alone does not establish coverage.

1. Identify requested data and API variants. Inspect supplied executable connector code and tests first. Prioritize the exact runtime's implementation and reproducible traces over descriptions of its behavior. Read official API documentation for the provider contract. Separate documented, verified, and unknown facts; specify minimal probes for discrepancies.
2. Inventory streams: grain, immutable key and namespace, create/update/delete and permission coverage, schema, null semantics, source time vs observation time. Classify each as snapshot, immutable feed, mutable incremental entity, revised bucket or child collection.
3. Read [Traversal and state](references/traversal.md). Describe exact initial, next, terminal and resumed requests and checkpoint transitions. Keep page tokens, durable bookmarks, watermarks and partition keys distinct.
4. Read [Data and failures](references/data.md). Research provider-specific failure signals in authentication and error documentation as well as endpoint references. Require a sourced wire decision table with exact header names and values, status codes, and body paths/codes where applicable. Define the check, retry, and completion gates before allowing state advancement, replacement, or deletion inference.
5. Use [Component mapping](references/components.md) to map each behavior in the pinned Airbyte runtime, starting with the [YAML reference](https://docs.airbyte.com/platform/connector-development/config-based/understanding-the-yaml-file/reference). Verify the actual schema, implementation and wire behavior. Pin the tested runtime/image separately from the manifest version. If required behavior cannot be expressed, identify the blocker and a lossless alternative or leave the stream unsupported. Never substitute a timestamp for an opaque durable bookmark without a coverage argument. Generate Python only if requested.
6. Apply [Verification and handoff](references/verification.md). If asked for prose, return an implementation contract and acceptance cases without YAML. Label unrun checks and unresolved guarantees explicitly.
