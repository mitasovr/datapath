# Resource authoring

Read this reference when creating or changing a Datapath project or resource.

## Source boundary

A repository owns `.datapath/project.json` and one or more indexed resource
directories. The runtime may combine resources from many repositories. Keep
source declarations portable and do not commit machine-specific instance state.

Start an absent project with:

```sh
datapath init <repository>
```

Inspect the versioned schemas and a nearby working resource before adding new
declaration kinds. Prefer native formats where Datapath already delegates to a
platform: GraphQL documents, SQL, Vega-Lite specifications, and Hasura OpenDD.

## Resource index

The resource `index.json` is the inventory. Add a file to the index only when it
exists and is part of the resource. Keep ids lowercase and stable. Resource,
subgraph, connection, query, interface, and visualization identities must remain
collision-safe when several projects share one runtime.

For the currently supported UI path:

1. Declare the GraphQL operation in the resource index.
2. Declare a visualization that names that query and references its Vega-Lite
   specification.
3. Reference the visualization from the json-render interface tree.
4. Keep data extraction or transformation explicit in the visualization
   declaration rather than hiding it in the renderer.

For Steampipe and Hasura:

1. Pin the external plugin version.
2. Keep credentials out of committed config.
3. Put repeatable relational preparation in SQL views.
4. Give the Hasura subgraph a valid `graphql.scope`.
5. Expect GraphQL entities to be composed under
   `resource__scope__entity` naming.

Run JSON diagnostics after every coherent edit:

```sh
datapath validate --project <repository>/.datapath --json
```

Do not reproduce compiler output in source files and do not infer that a valid
declaration is operational until the runtime health and requested query pass.
