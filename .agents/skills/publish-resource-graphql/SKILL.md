---
name: publish-resource-graphql
description: Select and declare GraphQL models, fields, permissions and relationships for consumers of a Datapath resource. Use when authoring or changing its Hasura subgraph.
---

For a resource UI consumer, use [$create-react-resource-ui](../create-react-resource-ui/SKILL.md).
Apply [resource independence](../../../docs/05-resource-model.md#resource-independence)
to both producer and consumer. Do not tailor a resource's queries, SQL, schema
or permissions to a named peer. Verify the same contract with another peer
and without a binding. Workers can read data from their own subgraph. Dependency
membership does not grant access to other subgraphs. A grant does
not imply optional relationships. Never infer them from the peer's identity.
Discuss missing capabilities and get user approval before changing shared
contracts or adding grants. Do not switch to a declarative query component.

Every Worker can inspect role-visible metadata through `__schema` and
`__type`, including models outside its data grants. Keep schema descriptions
and defaults free of secrets. Verify field support through introspection and
check data grants separately. See [Worker permissions](../../../docs/24-resource-ui.md#worker-permissions).

For persistent user changes, publish the [resource SQL projection](../../../docs/21-append-only-field-journals.md#user-changes-to-source-data)
that combines the source with its Form API journal. Do not expose raw inputs
for client-side reconciliation.

For [managed DuckDB](../../../docs/duckdb-rest.md#datapath-driver), omit
`storage`. SQL models and CSV seeds activate the build independently of
Hasura, forms or REST. The runtime supplies the dbt project defaults,
standard macros and owner schema. Publish selected relations and explicit
role permissions separately. Verify a repeated build preserves journal rows.
Keep existing SQLite declarations intact during DuckDB authoring.

Follow [Selecting models for Hasura](../../../docs/05-resource-model.md#selecting-models-for-hasura). Use the consumer query to justify each published model. Check existing names, role permissions, and nested query results when adding a relationship. For the table browser, check whether the existing `browse_table` model already serves the required data.
