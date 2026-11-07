# Cross-platform resource runtime boundary

Status: first-release architecture contract, version 1, updated 2026-10-28.

This document defines which behavior is portable Rust and which behavior is a
desktop, iOS, or future Android adapter. It is the canonical boundary for the
runtime migration. The [Form API contract](16-form-api.md) remains the protocol
authority; this document assigns implementation ownership. The concrete Swift
and future Android mapping is defined in [the mobile binding contract](19-mobile-bindings.md).

## Principles

- Resource behavior has one implementation in shared Rust.
- Platforms provide capabilities and lifecycle signals, not domain rules.
- The Rust API is transport-independent. HTTP is one desktop adapter, not the
  internal interface used by every client.
- Persistent state changes are transactional, retry-safe, and observable.
- Platform adapters must not duplicate business logic.
- Mobile composition is fixed only after the benchmark gate in this document.

## Proposed crate boundaries

The names are working package names. Their responsibilities are normative even
if Cargo workspace naming changes during implementation.

| Crate | Responsibility | Must not own |
| --- | --- | --- |
| `datapath-resource` | resource discovery, registry, JSON Schema compilation and validation, stable diagnostics | HTTP, UIKit, Android lifecycle |
| `datapath-form` | single and batch entity preparation, discriminator resolution, validation orchestration, returned persisted entities | platform UI, file pickers |
| `datapath-storage` | SQLite schema initialization, transactions, event inserts, file-store paths, atomic file adoption | OCR, Share Extension lifecycle |
| `datapath-processing` | portable XLS, XLSX, CSV, TSV, and PDF dispatch plus durable job orchestration | background scheduling policy |
| `datapath-extract` | extraction DSL, Layout IR, and portable native-text PDF parsing | Vision, ML Kit, platform UI |
| `datapath-runtime` | composes the crates, owns handles, coordinates startup and shutdown | platform presentation |
| platform bindings | convert native types, deliver capabilities and lifecycle calls | validation, storage, queue, or retry rules |

Dependency flow points inward: bindings and transports depend on
`datapath-runtime`; orchestration depends on the focused crates; core crates do
not depend on Swift, Objective-C, Kotlin, Java, browser, or Node.js packages.

## Ownership matrix

| Capability | Shared Rust | Desktop | iOS | Android |
| --- | --- | --- | --- | --- |
| Project manifest, resource discovery, and schemas | owns | supplies one project path | supplies one bundled or App Group project path | supplies one app-private project path |
| Form API semantics | owns | HTTP adapter | direct binding, optional loopback adapter | direct binding |
| SQLite schema and transactions | owns | supplies storage root | supplies App Group/application root | supplies application root |
| UUID derivation | owns portable algorithm; UI may precompute declared inputs | web component | binding when native UI needs it | binding when native UI needs it |
| File adoption and durable metadata | owns atomic protocol | filesystem capability | App Group capability | content resolver/application capability |
| Queue, leases, retry, progress | owns | process runner | app/extension lifecycle signals | worker lifecycle signals |
| XLS, XLSX, CSV, TSV parsing | owns | invokes | invokes | invokes |
| Native-text PDF | owns portable parser and normalized Layout IR | invokes | invokes through binding | invokes through binding |
| OCR pixels | consumes normalized adapter output | optional desktop adapter | Vision adapter | PDF renderer and OCR adapter |
| Background execution | exposes resumable work | service/process policy | BackgroundTasks and extension policy | WorkManager policy |
| Resource UI | emits/queryable resource state | web/json-render | Swift host plus web/json-render | Android host plus web/json-render |
| Hasura composition | exposes data sources and metadata | full composition by default | benchmark-selected composition | benchmark-selected composition |

Shared Rust owns every rule that changes the meaning of a resource entity or
job. Desktop, iOS, and Android own only environment-specific acquisition,
presentation, scheduling, and native extraction.

## Lifecycle and ownership

The public boundary uses an opaque runtime handle. Creation receives immutable
configuration and capability objects. The handle exclusively owns Rust runtime
state, database pools, active operations, and any internal executor. A platform
may retain the handle but cannot access its memory or move it across an FFI
boundary without the generated binding's thread-safety guarantee.

Each async call returns an operation handle. Operation handles belong to their
runtime, have one terminal result, and may be released after completion or
cancellation. Callbacks and streams retain no platform objects after their
documented completion. Rust copies strings and byte buffers unless the binding
explicitly exposes a scoped borrow.

Starting the same configured runtime twice must either return the existing
logical instance or a typed `already_running` error; it must not create two
queue workers for one storage root.

## Concurrency and async operations

Rust exposes asynchronous operations for file adoption, extraction, entity
submission, queue draining, and shutdown. The binding maps them to Swift
`async` functions and later Kotlin suspending functions. Blocking SQLite and
parser work runs outside UI executors.

SQLite writes use bounded transactions. A batch is validated before its write
transaction. A queue lease prevents two workers from processing the same job;
lease acquisition and state transition are one transaction. Progress events
are ordered per operation but ordering between independent operations is not
guaranteed.

No callback is made while a storage mutex or transaction is held. Platform
adapters choose the callback executor and must document whether delivery is on
the main thread.

## Cancellation

Every long-running operation accepts a cancellation token owned by shared
Rust. Platform cancellation sets that token; it does not destroy the runtime.
Operations check cancellation before expensive parsing, between pages or
worksheets, before transaction start, and before publishing a terminal state.

Cancellation before commit writes no extracted entities. Cancellation after a
committed durable transition returns the committed state and leaves resumable
work in the queue. Extension expiration and app backgrounding use the same
mechanism. Cancellation is idempotent and has the stable `cancelled` code.

## Error contract

The shared error value contains:

- a stable machine code;
- a safe user-facing message;
- an optional operation, entity index, and resource identifier;
- structured validation diagnostics;
- a retry classification: `never`, `after_input_change`, or `transient`;
- an internal cause chain available to local diagnostics without secrets.

Required code families include `invalid_resource`, `invalid_entity`,
`unknown_type`, `incompatible_storage`, `unsupported_input`, `cancelled`,
`storage_unavailable`, `storage_full`, `busy`, and `internal`. Bindings map the
structure without replacing it with platform-specific strings.

## Filesystem capabilities

Rust never discovers application directories by convention. Configuration
provides canonical roots for resources, databases, durable files, temporary
work, and optional caches. A capability states whether a root permits read,
create, atomic rename, delete, file coordination, and data-protection options.

Incoming content is copied to a temporary file in the destination filesystem,
synced as required, then atomically renamed before its queue event commits.
Paths stored in SQLite are relative to an assigned root. Rust rejects traversal,
symlink escape, and cross-root rename assumptions. iOS resolves App Group and
security-scoped sources; Android resolves content URIs; shared Rust receives a
readable stream or adopted file capability.

## Transport boundary

The internal API is typed Rust calls over runtime and operation handles.
Desktop exposes those calls through Axum routes such as `/api/forms` and health
checks. Mobile uses direct bindings unless benchmarks demonstrate that a
loopback HTTP boundary is smaller or operationally safer for a concrete UI.

HTTP JSON, FFI values, and future IPC all map to the same request, response,
and error types. Transport code may enforce body-size and authentication
limits, but cannot change validation, transaction, or queue semantics. Hasura
and NDC are query composition adapters; they are not the write-domain core.

After parity and desktop cutover, the TypeScript Form API is deleted. There is
no TypeScript forwarding service, thin compatibility adapter, or second set of
write semantics.

## Normalized extraction contract

Native adapters return a platform-neutral document result containing ordered
pages, tables, rows, cells, text, normalized bounds, and optional confidence.
Coordinates use a documented top-left normalized space. Adapters report
unsupported or low-confidence content explicitly rather than fabricating a
table.

Shared Rust assigns deterministic source order, converts normalized tables into
complete Form API entities, and commits each accepted batch atomically. Native
adapters do not generate `container_uuid`, `record_uuid`, field events, queue
transitions, or deletion semantics. Portable spreadsheet and delimited-text
parsers produce the same normalized result type.

Known document formats are compiled into a shared Rust format registry. Matching
uses only declared required, optional, and prohibited text observations; a
format without an explicit matcher uses its complete declared column-header set
as a fallback signature. The registry never resolves a tie by registration
order: no candidate is `unknown_format`, and equal best candidates are
`ambiguous_format`. Only an unambiguous winner may run its Layout IR mapping and
resolved output JSON Schema.

A resource publishes known formats through `extractionFormats` in `index.json`.
Each entry has a declaration-local `id`, a resource-relative extraction DSL
`file`, and a resource-relative output JSON `schema`. Active formats additionally
carry versioned runtime/provider metadata and golden fixtures. Compilation
rejects paths outside the resource and emits the portable
`compiled/processing/extraction-formats.json` registry. Every entry contains the
raw DSL, resolved schema, metadata, normalized Layout IR fixtures and
expectations, resource
identity, and a deterministic digest of all declared inputs. Consumers load
this artifact through `FormatRegistry::from_compiled_json`; that boundary
validates metadata, compiles every DSL, and replays fixtures in isolation before
the format becomes available for matching.

Semantic source matching is a separate boundary. Resources publish strict
`sourceFormats` JSON declarations that assign extracted tables to roles such as
`transaction_history`. Each role owns a Draft 2020-12 JSON Schema plus minimum
and maximum cardinality. The compiler emits
`compiled/processing/source-formats.json`; `SemanticRegistry` consumes only an
`ExtractedDataset`, requires every table to have exactly one valid role
assignment, and reports deterministic `no_match`, `matched`, or `ambiguous`
results. This registry never decides how PDF text is extracted and never uses
probabilistic confidence.

Target resources publish versioned `stableContracts`; compilation resolves
their JSON Schemas into `compiled/processing/stable-contracts.json`. A staging
view is read as JSON rows for the submitted import UUID and validated before
completion. Diagnostics identify the contract, view, row, instance path, and
schema path. Accepted normalized inputs are stored with the publication and
reconciled once in Rust across bank and owner scopes. SQLite commits the
validated rows and mapping revision together. GraphQL reads the resulting
`published_transactions` snapshot through the stable view. Failed imports keep
their raw rows for diagnosis and leave the public snapshot intact.

The processing receipt reports `storageMode: "snapshot"` and `validatedRows`.
Mapping changes apply to subsequently processed imports. Existing raw imports
from the former live-view path require a verified backfill before switching an
existing deployment to snapshot reads.

Validated PDF extraction records are projected into named semantic tables before
matching. The original layout remains a separate processing artifact. The iCard
XLS and PDF mappings opt into the `transaction_type` reconciliation anchor for
formats that describe the same operation with different text. The key still
includes provider, subject, timestamp, amount, and currency. Distinct bank
references and repeated rows within a source retain separate occurrences.
The representative prefers bank references and then the richer details field.
This policy matches exact normalized signatures and does not infer matches
between different timestamps or amounts.

Cross-row invariants are declared separately through `contractAssertions`.
The initial explicit capability is `sqlite` with typed `non_null` and `unique`
assertions; arbitrary SQL is not accepted. Identifiers are validated before
quoted SQL is generated, uniqueness may include scope columns, and violations
block publication instead of being hidden through filtering or `DISTINCT`.

## Shutdown contract

Shutdown stops accepting new operations, cancels or drains work according to
the requested mode, checkpoints resumable jobs, closes progress streams,
releases database pools, stops internal Tokio tasks and Axum listeners, and
then resolves. Repeated shutdown calls are safe.

The platform must await shutdown before releasing the final runtime handle.
Forced process termination is expected; committed queue and file states must be
recoverable on next start without cleanup code having run.

## Mobile benchmark gate

The existing iOS prototype embeds Hasura, Tokio, Axum, an NDC listener, and
SQLite behind loopback HTTP. That proves feasibility but does not select the
release composition.

Before making full Hasura embedding a mobile dependency, DP-FD6B5 measures
application and native-library size, cold and warm startup, peak and steady
memory, metadata resolution, representative extraction latency, background
transitions, and energy on simulator and physical devices. The comparison must
include a lighter direct-query/direct-binding composition.

The recorded decision selects one of these boundaries and its release budgets.
Until then, core crates must compile without Hasura, Axum, or a multithreaded
Tokio runtime; those components remain optional composition layers.

## Migration sequence

1. Create shared types and contract tests without changing the desktop route.
2. Implement Rust schema, Form API, and SQLite behavior against the existing
   TypeScript tests plus Rust-native transaction tests.
3. Add file storage, queue, and normalized extraction interfaces.
4. Expose Swift bindings and run the mobile benchmark gate.
5. Cut desktop wiring to Rust and verify behavioral parity.
6. Delete the TypeScript Form API implementation and dead dependencies.
7. Add Android bindings only when Android implementation work begins.

Every migration task follows the repository TDD workflow and preserves one
authoritative behavior implementation at the end of its cutover.
# Выбор целевого runtime при настройке источников

Для агентской настройки источника целевой проект — проект, привязанный к
выбранному запущенному инстансу. Рабочая папка агента не определяет этот выбор.
`datapath instances list --json` сообщает имена, состояния и пути проектов;
`datapath status --instance <name> --json` проверяет состояние и сообщает endpoint.
Имя инстанса, путь проекта и endpoint сохраняются вместе на всех этапах импорта.

Явный выбор пользователя или однозначный контекст загрузки/очереди имеет
приоритет и сохраняется в рамках задачи. Без такого выбора единственный
запущенный инстанс выбирается автоматически. При нескольких запущенных инстансах
агент спрашивает, какой изменять, до создания деклараций или отправки данных.
Даже одинаковый проект у двух инстансов не объединяет их очереди и данные.
При отсутствии запущенных инстансов требуется выбрать целевой проект/инстанс;
автоматический запуск не является частью настройки неизвестного файла.
Ошибка доступа к Docker или endpoint не доказывает отсутствие инстансов.
Явно запрошенная работа с декларациями офлайн допускает указанный пользователем
путь проекта без запущенного runtime.

Поиск форматов и стабильных контрактов ограничен скомпилированными реестрами
ресурсов, зарегистрированных в манифесте выбранного проекта, включая явно
подключённые внешние ресурсы. Другие проекты и инстансы не сканируются.

Фоновое обнаружение файлов — read-only исключение из необходимости выбирать
один инстанс: оно может проверить безопасные сводки очередей доступных инстансов
без вопросов пользователю. Предложение и последующий handoff сохраняют инстанс,
проект и endpoint каждого элемента; разбор требует однозначного выбора.
