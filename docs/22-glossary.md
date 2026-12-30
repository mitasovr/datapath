# Datapath glossary

Use these terms in project documentation, resource declarations, and task
descriptions. The linked guides explain the behavior behind the terms.

| Term | Meaning |
| --- | --- |
| [Application](resource-graph.md#launch-an-application) | A selected root resource and its reachable dependencies. |
| Project | The author's workspace. The selected resource defines the application. |
| [Resource](05-resource-model.md) | A portable package rooted at a directory containing `index.json`. |
| [Runtime instance](01-system-overview.md) | A named installation with a selected root, work directory, endpoint and lifecycle. |
| [Form API](16-form-api.md) | The write interface that validates submitted entities against registered schemas and writes them to their configured storage. |
| Entity | One submitted data object. Its `type` selects the registered data type used to validate and store it. A field change can be one entity. |
| [Append-only field change journal](21-append-only-field-journals.md) | A history of individual field changes. Each event records a container, a record, a field, its new value, and the time of recording. New events leave earlier events intact. |
| Field change event | One entry in the journal. In a table, it sets the value of one cell. Its event UUID identifies the change; the record UUID identifies the row. |
| Container / record / field | The three coordinates of a journaled value. In a table they mean table / row / column, respectively. |
| [Journaled attribute](21-append-only-field-journals.md) | A logical property of a record whose changes are stored as new field change events. The attribute key is carried in the event's `field` property and its new value in `value`. For example, `tag_kind` can be a journaled attribute with the value `merchant` or `group`; it can appear as a column in the current-state projection without being a physical column of the journal table. |
| Projection | A read model derived from stored events. A current-state projection returns the latest values; a history view returns the changes in order. |
| Logical deletion | Hiding a row by appending a deletion event while preserving its identity and earlier values. |
| [Source](09-source-lifecycle.md) | The origin of data brought into Datapath, such as a file, database, or external service. |
| [Extraction format](19-file-source-scope-audit.md) | A reusable declaration describing how to recognize an input layout and extract structured data from it. |
| [Semantic schema](19-file-source-scope-audit.md) | A declaration of what extracted fields mean and which values and types are valid. |
| [Stable data contract](19-file-source-scope-audit.md) | A versioned output schema shared by downstream consumers across different source layouts. |
| Contract mapping | A declaration that transforms source-specific fields into a stable data contract. |
| Processing job | A queued unit of work with its own identity and processing stage. |
| Replay | Running a previously received input through the configured pipeline again, for example after updating an extraction format or mapping. |
