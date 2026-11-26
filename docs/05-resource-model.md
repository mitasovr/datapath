# Resource model and runtime boundary

Status: MVP 1 contract, version 1, updated 2026-10-14.

For the schema-driven write protocol and declarative form grouping contract,
see [Form API contract](16-form-api.md).
For the optional event-modeling pattern built on that generic contract, see
[Append-only field journals](21-append-only-field-journals.md).
For the shared Rust crates and platform adapter contract, see
[Cross-platform runtime boundary](17-cross-platform-runtime-boundary.md).

## Purpose

The runtime is a universal compiler and executor for file-based declarations. It does not distribute specific user databases, Steampipe plugins, Airbyte connectors, GraphQL operations, or dashboards. These entities are described in the user's project and grouped into resources.

A coding agent follows skills to create and modify resources, invoke the CLI, restart the runtime, and verify the resulting data application. There is no administrative UI or control panel.

## Runtime ownership

Resources run on a shared Datapath runtime supplied by the platform. Resource
developers have access only to their resource project and the published
interfaces of the installed runtime. Access to runtime source code, internal
services, deployment configuration, and release controls belongs to the
platform maintainers.

Implement resource features using the installed runtime's supported
declarations and interfaces. For example, declare a resource-owned SQL view
and a Hasura model, then query the model through the shared `/graphql`
endpoint. A new endpoint, operation in a runtime-supplied connector, or UI
primitive is a platform capability that maintainers design and release
separately. Resource developers can use it once the installed runtime exposes
it.

## Resource data locations

Durable data belongs to a resource, not to a runtime instance. The project may
declare a default data root and may override the root for an individual resource:

```json
{
  "version": 1,
  "id": "analytics",
  "defaultResource": "home",
  "data": {"path": "../.datapath-data"},
  "resources": [
    {"path": "resources/home", "prefix": "home"},
    {
      "path": "/other/repository/reports",
      "prefix": "reports",
      "data": {"path": "/srv/datapath/reports"}
    }
  ]
}
```

Resolution order is the resource entry's `data.path`, then the project
`data.path` plus the resource ID, then the system project-data directory plus
the resource ID. Relative paths resolve from the project directory. The
resource-local `storage.path` remains relative to the resolved resource root.
Changing an instance name therefore does not select a different database.

Instance state still owns compiled artifacts, connector and engine metadata,
ports, diagnostics, and watcher state. Removing a resource from a project does
not delete its durable data. Concurrent writers to one resource root are not a
supported production topology; explicit locking is deferred while multiple
instances remain a debugging facility.

## Resource

A resource is a portable package describing a coherent set of related data-application details. Its entry point is an index file. A resource may contain:

- databases and sources, using PostgreSQL in the MVP and later other sources supported by Hasura and the runtime;
- Hasura subgraphs, metadata, and permissions;
- GraphQL operations;
- SQL operations and views for data preparation;
- versioned `contractMappings` that bind a recognized source format to a stable
  contract and a resource-owned staging view;
- json-render UI;
- visualizations and data bindings;
- references to Steampipe plugins;
- Airbyte connector and synchronization declarations;
- custom plugins and connectors;
- source-specific proxy and transformation configuration.

Example structure:

```text
.datapath/
  project.json
  resources/
    news_feed/
      index.json
      graphql/
        feed.graphql
        article-count.graphql
      hasura/
        subgraph.hml
        metadata/
      sql/
        daily-article-count.sql
      ui/
        page.json
      routes.json
      visualizations/
        articles-by-day.json
        articles-by-day.vl.json
      steampipe/
        plugins.json
      airbyte/
        sync.json
        connectors/
      proxy/
        source.json
```

Not every directory is required. A resource may contain only a GraphQL operation and a visualization, or only a source declaration.

## Strict declarative boundary

Resource source directories contain declarations only. Supported native formats
such as SQL, GraphQL, JSON Schema, Hasura OpenDD, and Vega/Vega-Lite remain
declarative inputs even when the runtime executes the resulting plan. Do not put
shell scripts, Python, JavaScript, TypeScript, test runners, build helpers, or
other executable application code under `.datapath/resources/<resource>/`.

Repository tests may validate a resource from outside the resource directory.
They may invoke `datapath validate`, compile declarations, run an isolated
runtime, query declared GraphQL operations, and inspect rendered behavior. If a
resource invariant needs a durable test but the installed declaration
vocabulary cannot express it, treat declarative test support as a separate
runtime capability. Discuss and design that capability explicitly; do not
smuggle an executable test into the resource.

When an existing resource contains executable code, review that case
individually before moving or deleting it. A repository test, a runtime plugin,
and a user-supplied connector have different ownership and packaging
requirements; none becomes a resource declaration merely because it is stored
under the resource path.

## Index file

`index.json` lists a resource's contents and relationships. It does not need to inline configuration: large or native specifications remain in separate files.

Version 1 example:

```json
{
  "version": 1,
  "id": "news_feed",
  "entrypoint": {"interface": "dashboard"},
  "interfaces": [{"id": "dashboard", "file": "ui/dashboard.json"}],
  "routing": {"file": "routes.json"},
  "queries": [{"id": "feed", "file": "graphql/feed.graphql"}],
  "steampipe": "steampipe/plugins.json",
  "sql": ["sql/daily-article-count.sql"],
  "hasura": "hasura/subgraph.json"
}
```

`routing.file` optionally references a versioned, resource-relative route tree.
Route paths are always relative to the resource mount point; absolute paths and
`.` or `..` path segments are invalid. Route IDs are stable within the complete
tree, while each node may select an interface, define an index route, or contain
ordered child routes:

```json
{
  "version": 1,
  "root": {
    "id": "root",
    "interface": "layout",
    "children": [
      {"id": "index", "index": true, "interface": "dashboard"},
      {"id": "article", "path": "articles/:articleId", "interface": "article"}
    ]
  }
}
```

The compiler rejects unknown interface references, duplicate route IDs,
colliding sibling paths, multiple index children, malformed dynamic segments,
and route files that escape their resource directory. Compiled frontend
resources contain the complete interface map and the validated route tree;
the legacy entrypoint interface remains available for resources without a route
tree.

The web runtime matches the browser pathname against the compiled tree. Static
routes take precedence over dynamic siblings, path parameters are URL-decoded,
and index children match an exhausted parent path. A routed layout places the
active child interface at a declarative `Outlet` element. A `popstate` update
replaces the nested interface without remounting an unchanged parent layout.
Unknown paths render a controlled not-found state. Resource selection may still
use the `resource` query parameter; page selection does not.

Route nodes may also declare typed page state stored in URL query parameters:

```json
{
  "id": "analytics",
  "path": "analytics",
  "interface": "analytics",
  "search": {
    "interval": {
      "type": "enum",
      "values": ["1h", "24h", "7d"],
      "default": "24h"
    },
    "tag": {
      "type": "array",
      "items": {"type": "string", "allowEmpty": false},
      "default": []
    }
  }
}
```

Supported scalar types are `string`, `enum`, `integer`, `number`, and
`boolean`. Arrays use repeated query keys, for example
`?tag=backend&tag=urgent`. Declarations are inherited along the active route
chain; a descendant cannot redeclare a name owned by an ancestor. Resources
that use the same public query key must declare compatible URL contracts so
that cross-resource navigation cannot reinterpret a preserved value.

### URL codec rules

Scalar parameters accept exactly one query value. A duplicate scalar key makes
the complete parameter invalid. Array parameters consume repeated keys in URL
order; if any item is invalid, the complete array is invalid. An invalid or
missing parameter resolves to its declared `default`, or remains absent when no
default exists. Parsing never rewrites browser history.

Strings preserve their decoded value, except that an empty value is invalid
when `allowEmpty` is `false`. Enum matching is exact and case-sensitive.
Booleans accept only `true` and `false`. Integers and numbers use plain decimal
grammar: an optional `+` or `-`, decimal digits, and an optional fractional part
with digits after the dot; a leading dot is also accepted. Whitespace,
exponents, hexadecimal notation, `NaN`, and infinities are invalid. Integer
parameters additionally reject fractional values. Minimum and maximum bounds
are inclusive.

Writing uses the canonical scalar representation produced from the typed
value: booleans become `true` or `false`, and JavaScript numbers use their
normalized decimal string. Explicit values are serialized even when equal to a
declared default. A key is omitted only when it is absent, `undefined`, or
explicitly removed by an action. Parsing an alternative accepted decimal such
as `+1` does not itself canonicalize the address; the next write of that typed
value emits `1`. Known keys are written once for scalars or as repeated keys for
arrays. Unknown keys, including repeated unknown keys, retain their existing
values and order.

### External location producers

`RouterAdapter` is the public notification boundary for URL state. Browser
`popstate` and `hashchange` are subscribed automatically. Code that changes
history outside the adapter must publish the change explicitly because
`history.pushState` and `history.replaceState` do not emit `popstate`:

```ts
window.history.replaceState(null, "", nextUrl);
router.notifyLocationChange();
```

`notifyLocationChange()` emits the same adapter notification used by
`navigate()`, so every subscriber reads a fresh `RouterLocation` snapshot
through `getLocation()`. External code must not synthesize `popstate`.

Declarative components change page parameters through `updateSearch`:

```json
{
  "type": "updateSearch",
  "set": {"interval": "24h", "tag": ["backend", "urgent"]},
  "remove": ["obsolete"],
  "history": "push"
}
```

The action updates the current URL atomically. Keys not mentioned by the action,
including unknown repeated keys, are preserved. `push` creates a browser-history
step; `replace` updates the current step. Route navigation follows the same
preservation rule and overlays its explicitly supplied search values.

`PageFilter` provides controlled text, select, multi-select, boolean, and date
inputs for declared parameters. Its canonical value always comes from the
typed `search` context; a user interaction dispatches `updateSearch` and the
control changes only when the router publishes the resulting location.

```json
{
  "type": "PageFilter",
  "props": {
    "control": "select",
    "parameter": "interval",
    "label": "Interval",
    "options": [
      {"value": "1h", "label": "Last hour"},
      {"value": "24h", "label": "Last day"}
    ],
    "history": "push",
    "clearable": true
  },
  "children": []
}
```

`multi-select` writes arrays as repeated query keys. Static option values may
be strings, numbers, or booleans and retain that type when dispatched.
`PageDateRangeFilter` binds its two native date inputs to separate string
parameters through `startParameter` and `endParameter`. Both components support
labels, disabled state, explicit `push` or `replace`, and removal through clear.
Text filters default to `replace`; discrete choices and dates default to
`push`. Temporary browser interaction state is local, but selected values are
never duplicated in component state.

For a finite list supplied by GraphQL, `select` and `multi-select` accept
`optionSource` instead of `options`:

```json
{
  "type": "PageFilter",
  "props": {
    "control": "multi-select",
    "parameter": "tag",
    "label": "Tags",
    "optionSource": {
      "source": "graphql",
      "queryId": "tags",
      "endpoint": "/graphql",
      "parameterBindings": {"category": "category"},
      "resultPath": ["data", "tags"],
      "valueField": "id",
      "labelField": "name",
      "descriptionField": "description",
      "countField": "count"
    }
  },
  "children": []
}
```

The runtime loads the complete option list eagerly and reloads it only when a
resolved GraphQL variable changes. `valueField` and `labelField` are required;
`descriptionField` becomes the native option tooltip and `countField` is shown
after the label. Loading, empty data, GraphQL failures, and malformed rows are
rendered explicitly. A selected URL value that is absent from the response is
kept as an `unavailable` option instead of being removed from the URL. This is
important for shared links, browser history, and dependent filters: the URL
remains the only source of truth even while the available option set changes.

Version 1 JSON Schemas are stored in `runtime/contracts/schemas`. Semantic rules that cross file boundaries are enforced by `datapath validate`.

### PDF extraction formats

`extractionFormats` registers reusable PDF-to-table extraction declarations.
Each entry names the extraction DSL and its output JSON Schema. An active format
also records versioned runtime/provider metadata and one or more golden fixtures:

```json
{
  "extractionFormats": [
    {
      "id": "bank_statement_pdf",
      "file": "extraction/bank-statement/format.yaml",
      "schema": "extraction/bank-statement/schema.json",
      "metadata": "extraction/bank-statement/metadata.json",
      "fixtures": [
        {
          "id": "monthly_statement",
          "input": "extraction/bank-statement/fixtures/monthly.layout.json",
          "expected": "extraction/bank-statement/fixtures/monthly.expected.json"
        }
      ]
    }
  ]
}
```

Fixture input is redacted or synthetic normalized Layout IR produced from a
representative PDF; it preserves format-significant headers and geometry but
not user content. The unchanged original remains governed by source storage and
queue retention and is replayed separately during source acceptance. The
compiler resolves every path inside the resource, embeds metadata and fixture
JSON in `processing/extraction-formats.json`, and calculates a digest over the
complete declaration. The Rust format registry validates metadata,
compiles the DSL, replays each fixture in isolation, validates the output
schema, and enforces the declared minimum quality before making the format
available for matching. A mismatch prevents registry activation.

The project-local `author-pdf-extraction-format` skill defines the agent
workflow for unknown, ambiguous, or broken PDFs. The resulting resource remains
declarative; inspection, comparison, debug rendering, and replay are Rust CLI
operations outside the resource.

### Contract mappings

`contractMappings` registers versioned, auditable decisions that connect a
recognized source format to a stable contract and a SQLite staging view. Each
entry points to a JSON declaration containing the source and target identities,
view id, confidence, explicit target-field mappings, assumptions, and
diagnostics. The SQL itself remains a dbt view model in the resource; expressions
inside the mapping declaration are audit metadata and are never executed as a
second SQL path.

Only one active mapping for a source-format/contract pair can be selected
automatically. Proposals, mappings requiring confirmation, multiple active
candidates, contract validation failures, and relational assertion failures all
block activation. The compiler emits the deterministic registry as
`processing/contract-mappings.json`.

Source-format identity and source-instance identity are separate. A format
describes reusable file structure and must not embed the current user, family
member, bank, account connection, or uploaded file. A resource may store those
values as an ordinary Form API entity and open uploads from that entity's
routed page. The importing data type declares `sourceInstance` with the source
data type, id field, and snapshot field mapping. The client submits only the
stable instance UUID; Form API resolves provider and subject from durable
storage and snapshots them into the raw import row. Consequently the same format
and mapping can serve several family members, while transaction reconciliation
keeps provider and subject as explicit deduplication boundaries. An upload
without that snapshot remains reviewable instead of receiving fabricated
identity.

The project-local `configure-file-source` skill composes these declarations for
one explicitly selected unknown file or `needs_agent` queue item. It reuses the
same extraction and checkpoint path as Form API and the worker, delegates PDF
layout authoring to `author-pdf-extraction-format`, and activates a mapping only
after source matching, contract validation, assertions, and non-agent replay
all succeed. Queue discovery is deliberately separate and cannot start source
authoring silently in an unrelated session.

## Source and derived files

Resource files are the source of truth. The runtime performs these stages:

```text
resource declarations
        ↓
discovery and validation
        ↓
dependency graph
        ↓
execution plan
        ↓
native service configuration
        ↓
running services and data application
```

The runtime may transform user declarations into any suitable internal representation, including Hasura metadata, Steampipe configuration, Airbyte job definitions, an optimized UI specification, or one execution plan.

Derived files are reproducible from resources, are not edited by users or agents, are not a second source of truth, may live in a cache directory or Docker volume, and may be deleted and rebuilt.

## Native formats and custom DSLs

The system does not attempt to replace every external format with one language.

1. Use an external system's native file format when it fully describes the required entity.
2. Introduce a thin custom DSL when selection, composition, cross-system references, environment resolution, or lifecycle orchestration is required.
3. Compile the custom DSL into native configuration.
4. Do not wrap or modify native specifications without a concrete need.

| Area | Source format |
|---|---|
| Hasura | Primarily native Hasura format |
| GraphQL | Native `.graphql` files |
| SQL | Native `.sql` files |
| json-render | Native UI specification with platform references |
| Vega/Vega-Lite | Native specification referenced from a UI component |
| Airbyte | Orchestration DSL; custom connectors remain in native Airbyte format |
| Steampipe | DSL for plugin selection, versions, connections, and composition |
| Proxy | Platform DSL when no suitable external contract exists |

## External plugins and connectors

The runtime contains Steampipe and Airbyte adapters, but not a catalog of user integrations. A resource may reference a registry integration, pin its version, specify runtime parameters, read secret values from the environment, or reference a local user implementation.

Conceptual secret reference:

```json
{
  "token": {"$env": "NEWS_API_TOKEN"}
}
```

The runtime must validate that the variable exists without disclosing its value in diagnostics or generated files whenever possible.

## UI and visualization

json-render describes interface structure but must not contain application-specific data-fetching logic. Each chart or task tracker is a UI component with its own data binding and specification.

Built-in component props are defined by
`runtime/contracts/schemas/component.schema.json`, which is referenced by the
top-level UI schema. Props are strict: a component declaration cannot contain a
property that its component contract does not declare. Action-bearing props
reference the shared action schema and annotate the context they provide with
the extension keyword `x-datapath-action-context`. Standard JSON Schema
validators ignore the extension, while Datapath semantic validation uses it to
check context scopes.

For example, `DataTable.rowAction` provides an open `row` object and a
non-negative integer `rowIndex`. The row fields remain dynamic and are checked
when an action is resolved unless a future data-source result schema can refine
them statically. Components and callbacks that do not exist in the runtime are
not predeclared by the schema.

`Query` publishes the value selected by `resultSelector` under its `as` alias
without changing the value's JSON shape. `ForEach` explicitly repeats its child
template when that value is an array:

```json
{
  "type": "ForEach",
  "props": {
    "items": {"$context": ["todos"]},
    "as": "todo",
    "indexAs": "todoIndex",
    "itemKey": ["uuid"]
  },
  "children": ["todo-title"]
}
```

Each iteration adds the item alias and optional zero-based index alias to the
inherited runtime context. Nested loops retain outer aliases. `itemKey` is a
plain non-empty string path inside each item, not an expression object; it is
used only for a stable render key. Empty arrays render no children, while a
non-array `items` value produces a controlled runtime error.

After structural validation, CLI and compiler semantic validation inspect every
reference nested in an action and check its first path segment against the
scopes declared by the action-bearing prop. CLI diagnostics use `DP062` and
include the element, prop, and complete reference location. Validation stops at
the scope boundary for open objects such as `row`; missing row fields remain a
runtime concern.

The `navigate` action addresses a local route by its stable ID. The runtime
materializes `params` and `search` through the shared action resolver, requires
an exact set of dynamic path parameters, URL-encodes path values, and performs a
round-trip match before changing browser history. Search keys and structured
JSON values are serialized deterministically. `history` defaults to `push` and
may be set to `replace`.

Resources are independent declarations. They do not import, mount, or assign
URL prefixes to other resources. The project owns composition, prefixes, and
the default selection. At runtime, every resource receives a safe catalog:

```json
[
  {"id": "dashboard", "label": "dashboard", "isDefault": true, "isCurrent": true},
  {"id": "todos", "label": "todos", "isDefault": false, "isCurrent": false}
]
```

The catalog is available as `$context.resources`; it intentionally excludes
filesystem paths and project-owned prefixes. A resource table of contents can
iterate over it with `ForEach`. Cross-resource navigation addresses the target
by resource ID and may additionally name one of that resource's internal routes:

```json
{
  "type": "navigate",
  "to": {
    "resource": {"$context": ["availableResource", "id"]}
  }
}
```

The runtime resolves the target prefix from the compiled project catalog.
Unknown resource IDs fail without partially changing browser history. The `/`
URL redirects to the default resource prefix; it is not part of that resource's
internal route space. Every resource, including the default, remains isolated
below its prefix, preventing route collisions.

`DataTable.rowAction` adds the selected `row` and zero-based `rowIndex` to the
common action context. Actionable rows remain native table rows, enter the tab
order, and respond to Enter or Space as well as pointer activation. Events from
interactive descendants such as links and buttons do not bubble into a second
row action. Resolver or handler failures are shown without changing the current
route.

For selection-oriented tables, `rowSelection` replaces `rowAction` with a
controlled selection backed by a declared string search parameter. Its
`valueField` names the scalar row field written through `updateSearch`; the
matching row exposes `aria-selected=true` and the `is-selected` visual state.
Pointer activation, Enter, Space, browser history, and direct URLs therefore
share the same state transition. `rowActions` adds a per-row accessible actions
menu. Every item has a label and a declarative action resolved with the same
open `row` and `rowIndex` context. Menu interaction never triggers row
selection.

```json
{
  "rowSelection": {"parameter": "task", "valueField": "uuid"},
  "rowActions": [
    {
      "label": "Edit",
      "action": {
        "type": "navigate",
        "to": {
          "route": "editTodo",
          "params": {"todoId": {"$context": ["row", "uuid"]}}
        }
      }
    }
  ]
}
```

Declare a chart with `Vega` or `VegaLite`. The project task tracker uses
`TaskTracker`. These components declare their GraphQL query and reference a
separate specification directly.

```json
{
  "type": "VegaLite",
  "props": {
    "spec": {"$file": "../visualizations/articles-by-day.vl.json"},
    "data": {
      "source": "graphql",
      "queryId": "article_count",
      "endpoint": "/graphql",
      "parameterBindings": {"interval": "interval", "tags": "tags"},
      "resultPath": ["data", "news__feed__articles_by_day"]
    }
  },
  "children": []
}
```

The compiler resolves `props.spec.$file` relative to the UI file, within the
resource directory. A native Vega spec declares `{"name": "source"}` in its
`data` array. Datapath inserts GraphQL rows there and preserves other datasets.
For Vega-Lite, Datapath supplies the top-level data.

`parameterBindings` связывает имя GraphQL variable (слева) с объявленным
параметром страницы (справа). Runtime передаёт типизированное значение без
повторного строкового кодирования: number и boolean остаются скалярами, а
повторяющийся query-параметр остаётся массивом. Один GraphQL variable нельзя
одновременно задавать через `variables` и `parameterBindings`; неизвестный
параметр страницы также считается ошибкой декларации.

Идентичность запроса определяется итоговыми GraphQL variables. Поэтому
изменение связанного параметра повторно загружает соответствующий `Query`,
`DataTable`, `Vega`, `VegaLite` или `TaskTracker`, а изменение несвязанного параметра не вызывает
лишний запрос. При быстрой последовательности изменений предыдущий запрос
отменяется, и его запоздавший ответ не может заменить более новое состояние.

### Композиционные таблицы

Для таблицы с настраиваемыми заголовками и действиями используйте `Table`,
`TableHead`, `TableBody`, `TableRow`, `TableHeader` и `TableCell`. Данные получает
обычный `Query`, строки повторяет `ForEach`; `ActionButton` внутри заголовка или
ячейки выполняет декларативное действие. `TableCell.value` принимает выражение,
`format` — `text`, `number`, `datetime` или `link`; вместо value можно задать
дочерние компоненты. `TableHeader.sort` управляет `aria-sort` и принимает
`none`, `ascending`, `descending` или `other`.

Сортировка хранится в типизированных query-параметрах маршрута. Кнопка заголовка
выполняет `updateSearch`; GraphQL `order_by`, стрелка направления и `aria-sort`
вычисляются из одного `search` context. Таблица не сортирует строки локально.
Пример полной декларации: `banking/ui/transactions.json` в `examples/ui-vega`.

Для переключения раскладки и уровня данных ресурс может объединить кнопки в
`ActionGroup` и разместить группы внутри `Toolbar`. Кнопка получает `pressed`
из параметра маршрута и вызывает `updateSearch` при выборе. Свойство `disabled`
задаёт недоступное действие, например переход за границу страницы.

У составной таблицы `TableRow.selected` выделяет текущую строку.
`TableCell.action` делает само значение кнопкой, доступной с клавиатуры.
Для раскрытия истории передайте также `actionLabel`, `expanded` и при
необходимости `selected`. Источником этих значений служат те же координаты
записи и поля, по которым страница загружает историю. Изменение URL через
кнопку «Назад» восстанавливает визуальное состояние.

Общие выражения значений дополнены операторами:

- `$eq: [left, right]` — строгое сравнение значений;
- `$if: [condition, then, else]` — boolean-условие с вычислением только выбранной ветки;
- `$object: [[key, value], ...]` — построение объекта с вычисляемыми ключами.

Для `$object` запрещены пустые, повторяющиеся и опасные ключи (`__proto__`,
`prototype`, `constructor`). Поля сортировки и направления должны ограничиваться
enum маршрута. GraphQL variables остаются структурированными данными, а не
динамически собранным текстом запроса. При равных значениях задавайте дополнительные
ключи сортировки. Текущая SQLite-сортировка размещает null перед значениями при
`asc` и после значений при `desc`.

В [проекте браузера таблиц для drilldown](131-table-browser.md) описано, как
переиспользовать одну страницу для обычных таблиц и журналов разных ресурсов
через общую dbt-модель ячеек с восстановлением исходных строк и колонок.

## Contract between skills and runtime

Skills do not implement compilation or validation through prose instructions. They teach an agent to use a stable CLI and create resource files.

```text
agent + skills
    ↓ create or update
resource declarations
    ↓ validate, compile, start, or reload
CLI and runtime
    ↓ render
user data application
```

The CLI provides `init`, `validate`, `dev`, project resource editing, and named local
`start`, `restart`, `stop`, `status`, `logs`, and `config` commands. Validation
supports human-readable and JSON diagnostic reports with stable diagnostic
codes. The lower-level data runtime also provides compilation, candidate
promotion, lifecycle, logs, and configuration operations. Instance state and
compiled files live outside source repositories. Each instance binds one
project; automatic watch mode, candidate health checks, promotion, and rollback
are implemented.

## Delivery modes

Local and remote resource delivery share validation and compilation but use
different transports:

| Mode | Source | Intended behavior | Status |
| --- | --- | --- | --- |
| Development | current project path | temporary watch and fast feedback | partially implemented by `dev` |
| Persistent local | one bound project path | automatic validated rebuild after file changes | implemented |
| CI or remote | immutable resource bundle | authenticated, revisioned, atomic deployment | not implemented |

Following a local path does not mean loading partially written files into live
services. The runtime must debounce changes, create a consistent candidate
snapshot, validate and compile it, and retain the last known good build if the
candidate fails.

UI-only edits use a fast publication path. The watcher compiles into temporary
storage and compares every backend output with the active compilation. If the
backend, GraphQL documents, and nginx root redirect are unchanged, it publishes
only frontend declarations, without a candidate runtime or container restarts.
Diagnostics report `mode: "frontend-only"`. Backend, GraphQL document, and root
redirect changes retain the full candidate validation/promotion path.

Frontend compilation also emits immutable `snapshots/<revision>/` files and an
atomic `/runtime/revision.json` commit pointer. The pointer is installed after
the complete generation; previous snapshots remain available for in-flight
requests until a full runtime promotion replaces the compilation tree. Legacy
`index.json` and `resources/*.json` paths remain available.

The standard frontend reads the revision pointer once on page load. In
`datapath dev`, the browser checks it every second (`cache: no-store`).
On change it loads the entire new generation before updating React state. It
does not reload the document or modify the current URL; typed search state,
including sorting, stays authoritative. Unchanged revisions do not refetch the
resource payloads. Failed fetches keep the last working configuration and retry;
invalid source declarations are never published. Resource objects with unchanged
content retain their identity. A frontend bundle update itself still requires
loading the new application once. Declaration edits update live in dev;
reload the page to pick them up in the standard frontend.

Hasura subgraphs may be authored, tested, and compiled independently. A shared
runtime can reuse unchanged subgraph artifacts, but it must validate final
supergraph composition before activating the common GraphQL endpoint.

## Open questions

- migration rules for future declaration versions;
- collision-safe resource identities inside a project;
- compilation order and service lifecycle;
- environment-reference and secret schema;
- version pinning, acquisition, and trust for external plugins and connectors;
- representation of Airbyte and other stateful connector operational state;
- static GraphQL result typing beyond explicit `resultPath` mappings;
- expansion of visualization adapters;
- migration between declaration versions.

## Выбор моделей для Hasura

Начните с запросов потребителя ресурса. Для каждого экрана, отчёта или внешнего GraphQL-запроса определите нужные таблицы или представления, поля результата, фильтры, сортировку и роль чтения. Автор ресурса описывает выбранные модели и разрешения в subgraph, указанном в `index.json`. Создание таблицы в SQLite само по себе не публикует её через Hasura.

В Todos список задач читает `todo_list_state`, а браузер таблиц читает `browse_table`. Журнал `todo_list` доступен браузеру внутри этой модели. Проверочное представление `todo_write_violations` читает Form API внутри транзакции. Этим потребителям достаточно двух GraphQL-моделей.

Если клиенту нужен вложенный запрос, объявите связь в subgraph ресурса. Выберите тип связи по кардинальности, укажите исходные и целевые поля, проверьте уникальность цели для связи с одним объектом и доступ роли к целевым полям. Сохраняйте имена корневых полей, которыми уже пользуются клиенты. Проверьте декларации через `datapath validate`, затем выполните реальный запрос под ролью потребителя, включая переход по связи, если она нужна.
