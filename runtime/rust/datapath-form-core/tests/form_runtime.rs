use std::fs;

use datapath_form_core::{
    parse_registry, DataTypeDefinition, FormRuntime, RegistryDataType, RegistryStorage,
    RegistryView, StorageViewDefinition,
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

fn todo_definition_with_legacy_timestamp() -> DataTypeDefinition {
    let mut definition = todo_definition();
    definition.schema = json!({
        "type": "object",
        "additionalProperties": false,
        "required": ["type", "field", "value", "legacy_timestamp"],
        "properties": {
            "type": {"const": "todo_action"},
            "task_uuid": {"type": ["string", "null"]},
            "field": {"enum": ["title", "done"]},
            "value": {"type": ["string", "null"]},
            "legacy_timestamp": {"type": "string"}
        }
    });
    definition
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

fn runtime(root: &TempDir) -> FormRuntime {
    FormRuntime::new(root.path(), vec![todo_definition()]).expect("runtime initializes")
}

fn database(root: &TempDir, resource: &str, file: &str) -> Connection {
    Connection::open(root.path().join(resource).join(file)).expect("database opens")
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
fn removes_columns_no_longer_declared_without_copying_their_values() {
    let root = TempDir::new().unwrap();
    let legacy_runtime = FormRuntime::new_with_views(
        root.path(),
        vec![todo_definition_with_legacy_timestamp()],
        vec![StorageViewDefinition {
            resource_id: "todos".into(),
            storage_path: "todos.sqlite".into(),
            name: "current_todos".into(),
            query: "select value, legacy_timestamp from todo_events".into(),
        }],
    )
    .expect("legacy runtime initializes");
    let persisted = legacy_runtime
        .submit(json!({
            "type": "todo_action",
            "field": "title",
            "value": "Preserve me",
            "legacy_timestamp": "2000-01-01T00:00:00Z"
        }))
        .expect("legacy record persists");
    let created_at = persisted["created_at"].as_str().unwrap().to_owned();
    drop(legacy_runtime);

    let runtime = FormRuntime::new_with_views(
        root.path(),
        vec![todo_definition()],
        vec![StorageViewDefinition {
            resource_id: "todos".into(),
            storage_path: "todos.sqlite".into(),
            name: "current_todos".into(),
            query: "select value, created_at from todo_events".into(),
        }],
    )
    .expect("updated runtime replaces dependent views and removes undeclared columns");
    let connection = database(&root, "todos", "todos.sqlite");
    let columns = connection
        .prepare("pragma table_info(todo_events)")
        .unwrap()
        .query_map([], |row| row.get::<_, String>(1))
        .unwrap()
        .collect::<Result<Vec<_>, _>>()
        .unwrap();
    assert_eq!(columns.len(), 5);
    assert!(!columns.contains(&"legacy_timestamp".to_owned()));
    for expected in ["uuid", "created_at", "task_uuid", "field", "value"] {
        assert!(columns.contains(&expected.to_owned()));
    }
    let preserved = connection
        .query_row("select value, created_at from todo_events", [], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
        })
        .unwrap();
    assert_eq!(preserved, ("Preserve me".to_owned(), created_at));
    drop(connection);

    let error = runtime
        .submit(json!({
            "type": "todo_action",
            "field": "title",
            "value": "Reject legacy input",
            "legacy_timestamp": "2000-01-01T00:00:00Z"
        }))
        .unwrap_err();
    assert_eq!(error.code(), "invalid_entity");
}

#[test]
fn adds_new_nullable_columns_before_recreating_dependent_views() {
    let root = TempDir::new().unwrap();
    let legacy = FormRuntime::new(root.path(), vec![todo_definition()]).unwrap();
    legacy
        .submit(json!({"type": "todo_action", "field": "title", "value": "Preserve me"}))
        .unwrap();
    drop(legacy);

    let mut upgraded = todo_definition();
    upgraded.schema["properties"]["source_instance_id"] = json!({"type": ["string", "null"]});
    let runtime = FormRuntime::new_with_views(
        root.path(),
        vec![upgraded],
        vec![StorageViewDefinition {
            resource_id: "todos".into(),
            storage_path: "todos.sqlite".into(),
            name: "source_history".into(),
            query: "select uuid, source_instance_id from todo_events".into(),
        }],
    )
    .expect("nullable additive migration succeeds before the view is created");

    let connection = database(&root, "todos", "todos.sqlite");
    let preserved: (String, Option<String>) = connection
        .query_row(
            "select value, source_instance_id from todo_events",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    assert_eq!(preserved, ("Preserve me".into(), None));
    let history_count: i64 = connection
        .query_row("select count(*) from source_history", [], |row| row.get(0))
        .unwrap();
    assert_eq!(history_count, 1);
    drop(runtime);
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

    assert_eq!(error.code(), "invalid_entity");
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
fn derives_required_and_nullable_sqlite_columns_from_schema() {
    let root = TempDir::new().unwrap();
    let _runtime = runtime(&root);
    let connection = database(&root, "todos", "todos.sqlite");
    let columns = connection
        .prepare("pragma table_info(todo_events)")
        .unwrap()
        .query_map([], |row| {
            Ok((
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
                row.get::<_, i64>(3)?,
            ))
        })
        .unwrap()
        .collect::<Result<Vec<_>, _>>()
        .unwrap();

    assert!(columns.contains(&("field".into(), "TEXT".into(), 1)));
    assert!(columns.contains(&("value".into(), "TEXT".into(), 0)));
    assert!(columns.contains(&("task_uuid".into(), "TEXT".into(), 0)));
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
fn initializes_declared_views_before_the_runtime_is_ready() {
    let root = TempDir::new().unwrap();
    let runtime = FormRuntime::new_with_views(
        root.path(),
        vec![todo_definition()],
        vec![StorageViewDefinition {
            resource_id: "todos".into(),
            storage_path: "todos.sqlite".into(),
            name: "current_todos".into(),
            query: "select value from todo_events where field = 'title'".into(),
        }],
    )
    .expect("runtime and views initialize");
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
                views: vec![RegistryView {
                    name: "audit_current".to_owned(),
                    query: "SELECT value FROM audit_events".to_owned(),
                }],
            },
            write_check: None,
            source_instance: None,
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

    let invalid_binding = parse_registry(
        br#"{"import":{"type":"import","table":"imports","resourceId":"one","storage":{"driver":"sqlite","path":"one.sqlite"},"sourceInstance":{"type":"missing_source","idField":"source_instance_id","snapshotFields":{"provider_id":"provider_id"}},"schema":{"type":"object","properties":{"type":{"const":"import"},"source_instance_id":{"type":"string"},"provider_id":{"type":"string"}}}}}"#,
    )
    .unwrap();
    assert!(FormRuntime::from_registry(root.path(), invalid_binding)
        .unwrap_err()
        .to_string()
        .contains("unknown data type missing_source"));
}

#[test]
fn write_check_observes_final_batch_state_and_rolls_back_invalid_batches() {
    let registry = parse_registry(br#"{
      "todo_action": {
        "type":"todo_action","resourceId":"todos","table":"todo_events",
        "storage":{"driver":"sqlite","path":"todos.sqlite","views":[
          {"name":"invalid_todos","query":"SELECT 'missing title' AS message FROM todo_events t WHERE t.field = 'done' AND NOT EXISTS (SELECT 1 FROM todo_events title WHERE title.task_uuid = t.task_uuid AND title.field = 'title')"}
        ]},
        "writeCheck":"invalid_todos",
        "schema":{"type":"object","required":["type","task_uuid","field","value"],"properties":{
          "type":{"const":"todo_action"},"task_uuid":{"type":"string"},
          "field":{"type":"string"},"value":{"type":"string"}
        }}
      }
    }"#).unwrap();
    let root = TempDir::new().unwrap();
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
fn broken_write_check_rolls_back_the_insert() {
    let registry = parse_registry(
        br#"{
      "todo_action": {
        "type":"todo_action","resourceId":"todos","table":"todo_events",
        "storage":{"driver":"sqlite","path":"todos.sqlite","views":[
          {"name":"invalid_todos","query":"SELECT 'missing title' AS wrong_column"}
        ]},
        "writeCheck":"invalid_todos",
        "schema":{"type":"object","required":["type"],"properties":{"type":{"const":"todo_action"}}}
      }
    }"#,
    )
    .unwrap();
    let root = TempDir::new().unwrap();
    let runtime = FormRuntime::from_registry(root.path(), registry).unwrap();
    assert!(runtime.submit(json!({"type":"todo_action"})).is_err());
    let db = database(&root, "todos", "todos.sqlite");
    let count: i64 = db
        .query_row("SELECT count(*) FROM todo_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}
