use std::fs;

use datapath_form_core::{
    parse_registry, DataTypeDefinition, FormRuntime, RegistryDataType, RegistryStorage,
};
use rusqlite::Connection;
use serde_json::{json, Value};
use tempfile::TempDir;

fn todo_definition() -> DataTypeDefinition {
    DataTypeDefinition {
        type_name: "todo_action".into(),
        table: "todo_events".into(),
        resource_id: "todos".into(),
        storage_path: "todos.sqlite".into(),
        schema: json!({
            "type": "object",
            "additionalProperties": false,
            "required": ["type", "field", "value"],
            "properties": {
                "type": {"const": "todo_action"},
                "task_uuid": {"type": ["string", "null"]},
                "field": {"enum": ["title", "done"]},
                "value": {"type": ["string", "null"]}
            }
        }),
    }
}

fn audit_definition() -> DataTypeDefinition {
    DataTypeDefinition {
        type_name: "audit_action".into(),
        table: "audit_events".into(),
        resource_id: "audit".into(),
        storage_path: "audit.sqlite".into(),
        schema: json!({
            "type": "object",
            "additionalProperties": false,
            "required": ["type", "message"],
            "properties": {
                "type": {"const": "audit_action"},
                "message": {"type": "string", "minLength": 1}
            }
        }),
    }
}

const TODO_TABLE: &str = "CREATE TABLE todo_events (
    uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL,
    field TEXT NOT NULL, value TEXT, task_uuid TEXT
)";

fn provision(root: &TempDir, resource: &str, file: &str, sql: &str) -> Connection {
    fs::create_dir_all(root.path().join(resource)).unwrap();
    let db = database(root, resource, file);
    db.execute_batch(sql).unwrap();
    db
}

fn runtime(root: &TempDir) -> FormRuntime {
    provision(root, "todos", "todos.sqlite", TODO_TABLE);
    FormRuntime::new(root.path(), vec![todo_definition()]).expect("runtime initializes")
}

fn database(root: &TempDir, resource: &str, file: &str) -> Connection {
    Connection::open(root.path().join(resource).join(file)).expect("database opens")
}

#[test]
fn rejects_missing_form_storage_without_creating_it() {
    let root = TempDir::new().unwrap();
    let err = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap_err();
    assert!(err.to_string().contains("todos.sqlite"));
    assert!(!root.path().join("todos").exists());
}

#[test]
fn rejects_form_table_schema_drift_without_mutating_the_database() {
    for columns in [
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT",
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT, task_uuid TEXT, legacy TEXT",
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field INTEGER NOT NULL, value TEXT, task_uuid TEXT",
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT, value TEXT, task_uuid TEXT",
        "uuid TEXT PRIMARY KEY, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT, task_uuid TEXT",
        "uuid TEXT NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT, task_uuid TEXT",
        "uuid TEXT NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT, task_uuid TEXT, PRIMARY KEY (uuid, created_at)",
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT, field TEXT NOT NULL, value TEXT, task_uuid TEXT",
        "uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT, task_uuid TEXT, generated TEXT AS (value)",
    ] {
        let root = TempDir::new().unwrap();
        fs::create_dir(root.path().join("todos")).unwrap();
        let db = database(&root, "todos", "todos.sqlite");
        let ddl = format!("CREATE TABLE todo_events ({columns})");
        db.execute_batch(&ddl).unwrap();

        let error = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap_err();
        assert_eq!(error.code(), "invalid_resource", "{ddl}");
        assert!(error.to_string().contains("todo_events"), "{error}");
        let after: String = db
            .query_row("SELECT sql FROM sqlite_schema WHERE name = 'todo_events'", [], |row| row.get(0))
            .unwrap();
        assert_eq!(after, ddl);
    }
}

#[test]
fn rejects_views_where_form_tables_are_expected() {
    let root = TempDir::new().unwrap();
    fs::create_dir(root.path().join("todos")).unwrap();
    let db = database(&root, "todos", "todos.sqlite");
    db.execute_batch("CREATE VIEW todo_events AS SELECT NULL AS uuid, NULL AS created_at, NULL AS field, NULL AS value, NULL AS task_uuid").unwrap();

    let error = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap_err();
    assert_eq!(error.code(), "invalid_resource");
    assert!(error.to_string().contains("todo_events"));
}

#[test]
fn rejects_missing_form_table_in_an_existing_database() {
    let root = TempDir::new().unwrap();
    fs::create_dir(root.path().join("todos")).unwrap();
    let db = database(&root, "todos", "todos.sqlite");
    let error = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap_err();
    assert_eq!(error.code(), "invalid_resource");
    assert!(error.to_string().contains("todo_events"));
    assert_eq!(
        db.query_row("SELECT count(*) FROM sqlite_schema", [], |row| row
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn persists_one_valid_entity_with_system_fields() {
    let root = TempDir::new().unwrap();
    let runtime = runtime(&root);

    let persisted = runtime
        .submit(json!({"type": "todo_action", "field": "title", "value": "Write tests"}))
        .expect("valid entity persists");

    assert_eq!(persisted["type"], "todo_action");
    assert_eq!(persisted["value"], "Write tests");
    assert!(persisted["uuid"].as_str().unwrap().len() == 36);
    assert!(persisted["created_at"].as_str().unwrap().ends_with('Z'));
    let connection = database(&root, "todos", "todos.sqlite");
    assert_eq!(
        connection
            .query_row("select count(*) from todo_events", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        1
    );
}

#[test]
fn commits_a_valid_batch_in_request_order() {
    let root = TempDir::new().unwrap();
    let runtime = runtime(&root);

    let persisted = runtime
        .submit(json!([
            {"type": "todo_action", "field": "title", "value": "First"},
            {"type": "todo_action", "field": "title", "value": "Second"}
        ]))
        .expect("batch persists");

    let entities = persisted.as_array().unwrap();
    assert_eq!(entities[0]["value"], "First");
    assert_eq!(entities[1]["value"], "Second");
    let connection = database(&root, "todos", "todos.sqlite");
    let values = connection
        .prepare("select value from todo_events order by rowid")
        .unwrap()
        .query_map([], |row| row.get::<_, String>(0))
        .unwrap()
        .collect::<Result<Vec<_>, _>>()
        .unwrap();
    assert_eq!(values, vec!["First", "Second"]);
}

#[test]
fn validation_error_reports_index_and_writes_nothing() {
    let root = TempDir::new().unwrap();
    let runtime = runtime(&root);

    let error = runtime
        .submit(json!([
            {"type": "todo_action", "field": "title", "value": "Valid"},
            {"type": "todo_action", "field": "unknown", "value": "Invalid"}
        ]))
        .unwrap_err();

    assert_eq!(error.code(), "schema_validation_failed");
    assert!(error.to_string().contains("/field"));
    assert_eq!(error.index(), Some(1));
    let connection = database(&root, "todos", "todos.sqlite");
    assert_eq!(
        connection
            .query_row("select count(*) from todo_events", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn sqlite_failure_rolls_back_the_complete_batch() {
    let root = TempDir::new().unwrap();
    let runtime = runtime(&root);
    let connection = database(&root, "todos", "todos.sqlite");
    connection
        .execute_batch(
            "create trigger reject_forced_value before insert on todo_events
             when new.value = 'Force failure'
             begin select raise(abort, 'forced failure'); end;",
        )
        .unwrap();
    drop(connection);

    let error = runtime
        .submit(json!([
            {"type": "todo_action", "field": "title", "value": "Must roll back"},
            {"type": "todo_action", "field": "title", "value": "Force failure"}
        ]))
        .unwrap_err();

    assert_eq!(error.code(), "storage_unavailable");
    let connection = database(&root, "todos", "todos.sqlite");
    assert_eq!(
        connection
            .query_row("select count(*) from todo_events", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn rejects_batches_that_span_storage_instances() {
    let root = TempDir::new().unwrap();
    provision(&root, "todos", "todos.sqlite", TODO_TABLE);
    provision(
        &root,
        "audit",
        "audit.sqlite",
        "CREATE TABLE audit_events (
        uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, message TEXT NOT NULL
    )",
    );
    let runtime =
        FormRuntime::new(root.path(), vec![todo_definition(), audit_definition()]).unwrap();

    let error = runtime
        .submit(json!([
            {"type": "todo_action", "field": "title", "value": "No write"},
            {"type": "audit_action", "message": "Different storage"}
        ]))
        .unwrap_err();

    assert_eq!(error.code(), "incompatible_storage");
    for (resource, file, table) in [
        ("todos", "todos.sqlite", "todo_events"),
        ("audit", "audit.sqlite", "audit_events"),
    ] {
        let connection = database(&root, resource, file);
        let count: i64 = connection
            .query_row(&format!("select count(*) from {table}"), [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(count, 0);
    }
}

#[test]
fn preserves_required_nullable_and_optional_fields() {
    let root = TempDir::new().unwrap();
    let runtime = runtime(&root);
    let response = runtime
        .submit(json!({"type": "todo_action", "field": "title", "value": null}))
        .unwrap();
    assert!(response["value"].is_null());
    let connection = database(&root, "todos", "todos.sqlite");
    let stored = connection
        .query_row(
            "SELECT field, value, task_uuid FROM todo_events",
            [],
            |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, Option<String>>(1)?,
                    row.get::<_, Option<String>>(2)?,
                ))
            },
        )
        .unwrap();
    assert_eq!(stored, ("title".into(), None, None));
}

#[test]
fn rejects_a_storage_path_that_escapes_the_resource_root() {
    let root = TempDir::new().unwrap();
    let mut definition = todo_definition();
    definition.storage_path = "../outside.sqlite".into();

    let error = FormRuntime::new(root.path(), vec![definition]).unwrap_err();

    assert_eq!(error.code(), "invalid_resource");
    assert!(!fs::exists(root.path().join("outside.sqlite")).unwrap_or(false));
}

#[test]
fn startup_accepts_form_tables_alongside_unrelated_views() {
    let root = TempDir::new().unwrap();
    let db = provision(&root, "todos", "todos.sqlite", TODO_TABLE);
    db.execute_batch("CREATE VIEW unavailable AS SELECT value FROM missing_dependency")
        .unwrap();
    let mut previous = "todo_events".to_owned();
    for index in 0..10 {
        let view = format!("unrelated_{index}");
        db.execute_batch(&format!(
            "CREATE VIEW {view} AS SELECT l.value FROM {previous} l, {previous} r"
        ))
        .unwrap();
        previous = view;
    }
    FormRuntime::new(root.path(), vec![todo_definition()]).unwrap();
}

#[test]
fn preserves_an_externally_managed_view() {
    let root = TempDir::new().unwrap();
    let db = provision(&root, "todos", "todos.sqlite", TODO_TABLE);
    db.execute_batch(
        "CREATE VIEW current_todos AS SELECT value FROM todo_events WHERE field = 'title'",
    )
    .unwrap();
    let before: i64 = db
        .query_row("PRAGMA schema_version", [], |row| row.get(0))
        .unwrap();
    let runtime = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap();
    let after: i64 = db
        .query_row("PRAGMA schema_version", [], |row| row.get(0))
        .unwrap();
    assert_eq!(before, after);
    runtime
        .submit(json!({"type": "todo_action", "field": "title", "value": "Visible"}))
        .unwrap();

    let connection = database(&root, "todos", "todos.sqlite");
    let value: String = connection
        .query_row("select value from current_todos", [], |row| row.get(0))
        .unwrap();
    assert_eq!(value, "Visible");
}

fn _assert_json_value_is_public(_: Value) {}

#[test]
fn builds_the_runtime_from_the_portable_compiled_registry() {
    let root = TempDir::new().unwrap();
    let registry = std::collections::HashMap::from([(
        "audit_event".to_owned(),
        RegistryDataType {
            type_name: "audit_event".to_owned(),
            table: "audit_events".to_owned(),
            resource_id: "audit".to_owned(),
            storage: RegistryStorage {
                driver: "sqlite".to_owned(),
                path: "audit.sqlite".to_owned(),
            },
            write_check: None,
            schema: json!({
                "type": "object",
                "required": ["type", "value"],
                "properties": {
                    "type": {"const": "audit_event"},
                    "value": {"type": "string"}
                },
                "additionalProperties": false
            }),
        },
    )]);

    provision(
        &root,
        "audit",
        "audit.sqlite",
        "
        CREATE TABLE audit_events (
            uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, value TEXT NOT NULL
        );
        CREATE VIEW audit_current AS SELECT value FROM audit_events;
    ",
    );
    let runtime = FormRuntime::from_registry(root.path(), registry).unwrap();
    runtime
        .submit(json!({"type": "audit_event", "value": "ready"}))
        .unwrap();

    let database = database(&root, "audit", "audit.sqlite");
    let value: String = database
        .query_row("SELECT value FROM audit_current", [], |row| row.get(0))
        .unwrap();
    assert_eq!(value, "ready");
}

#[test]
fn portable_registry_rejects_duplicate_types_and_invalid_entries() {
    let duplicate = br#"{
        "event": {"type":"event","table":"events","resourceId":"one","storage":{"driver":"sqlite","path":"one.sqlite"},"schema":{}},
        "event": {"type":"event","table":"events","resourceId":"two","storage":{"driver":"sqlite","path":"two.sqlite"},"schema":{}}
    }"#;
    assert!(parse_registry(duplicate)
        .unwrap_err()
        .to_string()
        .contains("duplicate"));

    let root = TempDir::new().unwrap();
    let mismatched = parse_registry(
        br#"{"event":{"type":"other","table":"events","resourceId":"one","storage":{"driver":"sqlite","path":"one.sqlite"},"schema":{}}}"#,
    )
    .unwrap();
    assert!(FormRuntime::from_registry(root.path(), mismatched)
        .unwrap_err()
        .to_string()
        .contains("does not match"));

    let unsupported = parse_registry(
        br#"{"event":{"type":"event","table":"events","resourceId":"one","storage":{"driver":"postgres","path":"one.sqlite"},"schema":{}}}"#,
    )
    .unwrap();
    assert!(FormRuntime::from_registry(root.path(), unsupported)
        .unwrap_err()
        .to_string()
        .contains("unsupported storage driver"));

    let obsolete_binding = parse_registry(
        br#"{"import":{"type":"import","table":"imports","resourceId":"one","storage":{"driver":"sqlite","path":"one.sqlite"},"sourceInstance":{"type":"missing_source","idField":"source_instance_id","snapshotFields":{"provider_id":"provider_id"}},"schema":{"type":"object","properties":{"type":{"const":"import"},"source_instance_id":{"type":"string"},"provider_id":{"type":"string"}}}}}"#,
    );
    assert!(obsolete_binding
        .unwrap_err()
        .to_string()
        .contains("unknown field `sourceInstance`"));
}

#[test]
fn write_check_observes_final_batch_state_and_rolls_back_invalid_batches() {
    let registry = parse_registry(
        br#"{
      "todo_action": {
        "type":"todo_action","resourceId":"todos","table":"todo_events",
        "storage":{"driver":"sqlite","path":"todos.sqlite"},
        "writeCheck":"invalid_todos",
        "schema":{"type":"object","required":["type","task_uuid","field","value"],"properties":{
          "type":{"const":"todo_action"},"task_uuid":{"type":"string"},
          "field":{"type":"string"},"value":{"type":"string"}
        }}
      }
    }"#,
    )
    .unwrap();
    let root = TempDir::new().unwrap();
    provision(&root, "todos", "todos.sqlite", "
        CREATE TABLE todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, task_uuid TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL);
        CREATE VIEW invalid_todos AS SELECT 'missing title' AS message FROM todo_events t WHERE t.field = 'done' AND NOT EXISTS (SELECT 1 FROM todo_events title WHERE title.task_uuid = t.task_uuid AND title.field = 'title');
    ");
    let runtime = FormRuntime::from_registry(root.path(), registry).unwrap();
    let done = |id: &str| json!({"type":"todo_action","task_uuid":id,"field":"done","value":"yes"});
    let title =
        |id: &str| json!({"type":"todo_action","task_uuid":id,"field":"title","value":"Title"});
    let saved = runtime.submit(json!([done("one"), title("one")])).unwrap();
    assert_eq!(saved[0]["created_at"], saved[1]["created_at"]);
    let err = runtime
        .submit(json!([title("two"), done("missing")]))
        .unwrap_err();
    assert_eq!(err.code(), "constraint_violation");
    assert!(err.to_string().contains("missing title"));
    let db = database(&root, "todos", "todos.sqlite");
    let count: i64 = db
        .query_row("SELECT count(*) FROM todo_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 2);
}

#[test]
fn rejects_missing_or_invalid_write_checks_at_startup() {
    for relation in [
        "",
        "CREATE TABLE invalid_todos (message TEXT)",
        "CREATE VIEW invalid_todos AS SELECT 'missing title' AS wrong_column",
        "CREATE VIEW invalid_todos AS SELECT message FROM missing_dependency",
    ] {
        let root = TempDir::new().unwrap();
        provision(
            &root,
            "todos",
            "todos.sqlite",
            &format!("CREATE TABLE todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL); {relation}"),
        );
        let error =
            FormRuntime::from_registry(root.path(), todo_write_check_registry()).unwrap_err();
        assert!(error.to_string().contains("invalid_todos"), "{error}");
    }
}

fn todo_write_check_registry() -> datapath_form_core::DataTypeRegistry {
    parse_registry(
        br#"{
      "todo_action": {
        "type":"todo_action","resourceId":"todos","table":"todo_events",
        "storage":{"driver":"sqlite","path":"todos.sqlite"},
        "writeCheck":"invalid_todos",
        "schema":{"type":"object","required":["type"],"properties":{"type":{"const":"todo_action"}}}
      }
    }"#,
    )
    .unwrap()
}

#[test]
fn a_write_check_broken_after_startup_rolls_back_the_insert() {
    let registry = todo_write_check_registry();
    let root = TempDir::new().unwrap();
    let db = provision(
        &root,
        "todos",
        "todos.sqlite",
        "
        CREATE TABLE todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL);
        CREATE VIEW invalid_todos AS SELECT 'missing title' AS message;
    ",
    );
    let runtime = FormRuntime::from_registry(root.path(), registry).unwrap();
    db.execute_batch("DROP VIEW invalid_todos; CREATE VIEW invalid_todos AS SELECT 'missing title' AS wrong_column;").unwrap();
    assert!(runtime.submit(json!({"type":"todo_action"})).is_err());
    let count: i64 = db
        .query_row("SELECT count(*) FROM todo_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[test]
fn selects_flat_form_types_and_retains_the_selector_in_the_response() {
    let root = TempDir::new().unwrap();
    provision(&root, "todos", "todos.sqlite", TODO_TABLE);
    provision(
        &root,
        "audit",
        "audit.sqlite",
        "CREATE TABLE audit_events (
           uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, message TEXT NOT NULL
         )",
    );
    let mut audit = audit_definition();
    audit.schema = json!({
        "type": "object",
        "additionalProperties": false,
        "required": ["message"],
        "properties": {"message": {"type": "string", "minLength": 1}}
    });
    let runtime = FormRuntime::new(root.path(), vec![todo_definition(), audit]).unwrap();

    let inferred_todo = runtime
        .submit(json!({"field": "title", "value": "Flat", "uuid": 42, "created_at": null}))
        .unwrap();
    assert_eq!(inferred_todo["type"], "todo_action");
    assert!(uuid::Uuid::parse_str(inferred_todo["uuid"].as_str().unwrap()).is_ok());
    assert!(inferred_todo["created_at"].as_str().unwrap().ends_with('Z'));
    let inferred_audit = runtime.submit(json!({"message": "Inferred"})).unwrap();
    assert_eq!(inferred_audit["type"], "audit_action");
    let explicit_audit = runtime
        .submit(json!({"type": "audit_action", "message": "Selected", "uuid": "spoofed", "created_at": "spoofed"}))
        .unwrap();
    assert_eq!(explicit_audit["type"], "audit_action");
    assert_eq!(explicit_audit["message"], "Selected");
    assert!(uuid::Uuid::parse_str(explicit_audit["uuid"].as_str().unwrap()).is_ok());
    assert!(explicit_audit["created_at"]
        .as_str()
        .unwrap()
        .ends_with('Z'));

    let error = runtime.submit(json!({"message": 42})).unwrap_err();
    assert_eq!(error.code(), "no_matching_type");
    let error = runtime
        .submit(json!({"type": "todo_action", "message": "Wrong type"}))
        .unwrap_err();
    assert_eq!(error.code(), "schema_validation_failed");
}

#[test]
fn rejects_ambiguous_flat_forms_and_identifies_the_matching_types() {
    let root = TempDir::new().unwrap();
    let db = provision(
        &root,
        "audit",
        "audit.sqlite",
        "CREATE TABLE audit_events (
        uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, message TEXT NOT NULL
    )",
    );
    let mut audit = audit_definition();
    audit.schema = json!({"properties": {"message": {"type": "string"}}, "required": ["message"]});
    let mut duplicate = audit.clone();
    duplicate.type_name = "second_audit".into();
    let runtime = FormRuntime::new(root.path(), vec![audit, duplicate]).unwrap();

    let error = runtime.submit(json!({"message": "Ambiguous"})).unwrap_err();
    assert_eq!(error.code(), "ambiguous_type");
    assert_eq!(error.candidates(), ["audit_action", "second_audit"]);
    assert!(error.to_string().contains("audit_action, second_audit"));
    assert_eq!(
        db.query_row("SELECT count(*) FROM audit_events", [], |row| row
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn scoped_write_checks_only_reject_violations_in_the_current_batch() {
    let root = TempDir::new().unwrap();
    let db = provision(
        &root,
        "todos",
        "todos.sqlite",
        "CREATE TABLE todo_events (
            uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, value TEXT NOT NULL
        );
        INSERT INTO todo_events VALUES ('prior-uuid', 'prior-time', 'invalid');
        CREATE VIEW invalid_todos AS
            SELECT uuid, 'invalid value' AS message FROM todo_events WHERE value = 'invalid';",
    );
    let mut registry = todo_write_check_registry();
    registry.get_mut("todo_action").unwrap().schema = json!({
        "type": "object",
        "required": ["value"],
        "additionalProperties": false,
        "properties": {"value": {"type": "string"}}
    });
    let runtime = FormRuntime::from_registry(root.path(), registry).unwrap();
    runtime.submit(json!({"value": "valid"})).unwrap();
    let err = runtime
        .submit(json!([{"value": "also valid"}, {"value": "invalid"}]))
        .unwrap_err();
    assert_eq!(err.code(), "constraint_violation");
    assert_eq!(
        db.query_row("SELECT count(*) FROM todo_events", [], |row| row
            .get::<_, i64>(0))
            .unwrap(),
        2
    );
}
