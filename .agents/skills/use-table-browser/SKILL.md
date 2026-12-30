---
name: use-table-browser
description: Publish SQLite and DuckDB tables and views in the Datapath table browser, connect a provider, or investigate why a relation is missing from its catalog. Use for every Table Browser change, including catalog labels, provider names, navigation, drilldown and journal lineage.
---

Apply [resource independence](../../../docs/05-resource-model.md#resource-independence)
in both directions. Never adapt a provider to a specific browser instance.
Check existing branches as well as additions. Select optional optimizations
such as `row_cells` by inspecting the granted model with `__type`.
Never probe for unsupported fields or parse validation errors. Test the same
arbitrary ID both with and without support, and surface unrelated failures.

Keep the shared browser independent of individual providers. Never add a
provider name, ID, exact query root or special case to the browser to publish
or rename a resource. Use the Worker's actual grants and the provider's published model.
Apply display formatting uniformly. If a capability cannot be expressed by
the existing contract, discuss it before changing the contract. Verify with a
different provider ID and with no grants, and inspect the built browser asset.

When asked to add a table, connect a database, or diagnose a missing relation, start with the [table publishing guide](../../../examples/basic/table_browser/README.md). Identify the database owner and verify model discovery through GraphQL introspection under the current role. Check the exact query roots granted to the Worker. A standalone Table Browser starts with no grants. The launcher does not grant access to dependency data. Do not invent a manifest field to grant access. All Workers can inspect role-visible metadata through `__schema` and `__type`. A visible root without a grant must stay out of the catalog. Check the physical relation name, dbt node, and row key. After applying changes, confirm the catalog entry through GraphQL.

For drilldown and history, check the physical relation's granularity and the available tables against the provider catalog.
