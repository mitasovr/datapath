---
name: publish-resource-graphql
description: Select and declare GraphQL models, fields, permissions and relationships for consumers of a Datapath resource. Use when authoring or changing its Hasura subgraph.
---

For a resource UI consumer, use [$create-react-resource-ui](../create-react-resource-ui/SKILL.md).
Worker queries can only access the resource’s own subgraph. If the requested
view requires other roots, explain that boundary to the author before proposing
a resource-owned read model. Do not switch to a declarative query component.

Follow [Selecting models for Hasura](../../../docs/05-resource-model.md#selecting-models-for-hasura). Use the consumer query to justify each published model. Check existing names, role permissions, and nested query results when adding a relationship. For the table browser, check whether the existing `browse_table` model already serves the required data.
