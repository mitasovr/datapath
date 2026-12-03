---
name: publish-resource-graphql
description: Select and declare GraphQL models, fields, permissions and relationships for consumers of a Datapath resource. Use when authoring or changing its Hasura subgraph.
---

Follow [Selecting models for Hasura](../../../docs/05-resource-model.md#selecting-models-for-hasura). Use the consumer query to justify each published model. Check existing names, role permissions, and nested query results when adding a relationship. For the table browser, check whether the existing `browse_table` model already serves the required data.
