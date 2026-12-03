---
name: use-table-browser
description: Publish SQLite tables and views in the Datapath table browser, connect a provider, or investigate why a relation is missing from its catalog. Also use for browser drilldown and journal lineage.
---

When asked to add a table, connect a database, or diagnose a missing relation, start with the [table publishing guide](../../../examples/ui-vega/.datapath/resources/table_browser/README.md). Identify the database owner and verify model discovery through GraphQL introspection under the current role. Check the physical relation name, dbt node, and row key. After applying changes, confirm the catalog entry through GraphQL.

For drilldown and history, check the physical relation's granularity and the available tables against the provider catalog.
