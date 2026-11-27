mod common;

use std::collections::HashMap;
use std::fs;

use axum::body::{to_bytes, Body};
use axum::http::{Request, StatusCode};
use datapath_form_api::{
    build_router, load_registry, DataTypeRegistry, RegistryDataType, RegistryStorage,
};
use rusqlite::Connection;
use rust_xlsxwriter::Workbook;
use serde_json::{json, Value};
use tempfile::TempDir;
use tower::ServiceExt;

const XLS_FIXTURE: &[u8] =
    include_bytes!("../../datapath-processing-core/tests/fixtures/biff-statement-source.xls");

fn todo_registry(root: &std::path::Path) -> DataTypeRegistry {
    common::provision_database(root, "todos", "todos.sqlite",
        "CREATE TABLE IF NOT EXISTS todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT);",
    );
    HashMap::from([(
        "todo_action".into(),
        RegistryDataType {
            type_name: "todo_action".into(),
            table: "todo_events".into(),
            resource_id: "todos".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "todos.sqlite".into(),
            },
            write_check: None,
            schema: json!({
                "type": "object",
                "additionalProperties": false,
                "required": ["type", "field", "value"],
                "properties": {
                    "type": {"const": "todo_action"},
                    "field": {"enum": ["title", "done"]},
                    "value": {"type": ["string", "null"]}
                }
            }),
        },
    )])
}

fn spreadsheet_registry(root: &std::path::Path) -> DataTypeRegistry {
    common::provision_database(root, "spreadsheets", "spreadsheets.sqlite",
        "CREATE TABLE IF NOT EXISTS bank_imports (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, tables TEXT NOT NULL);",
    );
    HashMap::from([(
        "spreadsheet_import".into(),
        RegistryDataType {
            type_name: "spreadsheet_import".into(),
            table: "bank_imports".into(),
            resource_id: "spreadsheets".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "spreadsheets.sqlite".into(),
            },
            write_check: None,
            schema: json!({
                "type": "object",
                "additionalProperties": false,
                "required": ["type", "tables"],
                "properties": {
                    "type": {"const": "spreadsheet_import"},
                    "tables": {
                        "type": ["object", "array"],
                        "oneOf": [
                            {"$ref": "#/$defs/file"},
                            {"type": "array", "minItems": 2, "items": {"$ref": "#/$defs/file"}}
                        ]
                    }
                },
                "$defs": {
                    "file": {
                        "type": "object",
                        "required": ["meta", "tables"],
                        "properties": {
                            "meta": {"type": "object", "required": ["fileName", "mediaType"]},
                            "tables": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": ["name", "rows"],
                                    "properties": {
                                        "name": {"type": "string"},
                                        "columns": {"type": "array", "items": {"type": "string"}},
                                        "rows": {"type": "array"}
                                    }
                                }
                            }
                        }
                    }
                }
            }),
        },
    )])
}

fn pdf_registry(root: &std::path::Path) -> DataTypeRegistry {
    common::provision_database(root, "incoming_files", "incoming-files.sqlite",
        "CREATE TABLE IF NOT EXISTS pdf_imports (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, documents TEXT NOT NULL);",
    );
    HashMap::from([(
        "pdf_import".into(),
        RegistryDataType {
            type_name: "pdf_import".into(),
            table: "pdf_imports".into(),
            resource_id: "incoming_files".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "incoming-files.sqlite".into(),
            },
            write_check: None,
            schema: json!({
                "type": "object",
                "additionalProperties": false,
                "required": ["type", "documents"],
                "properties": {
                    "type": {"const": "pdf_import"},
                    "documents": {
                        "type": "object",
                        "required": ["layout", "meta"],
                        "properties": {
                            "layout": {
                                "type": "object",
                                "required": ["version", "source", "pages", "observations", "tables"]
                            },
                            "meta": {
                                "type": "object",
                                "required": ["fileName", "mediaType"]
                            }
                        }
                    }
                }
            }),
        },
    )])
}

async fn json_body(response: axum::response::Response) -> Value {
    let bytes = to_bytes(response.into_body(), usize::MAX).await.unwrap();
    serde_json::from_slice(&bytes).unwrap()
}

#[tokio::test]
async fn serves_health_and_persists_single_and_batch_json() {
    let root = TempDir::new().unwrap();
    let app = build_router(todo_registry(root.path()), root.path()).unwrap();
    let health = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/healthz")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(health.status(), StatusCode::OK);

    let single = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({"field": "title", "value": "Single"}).to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(single.status(), StatusCode::CREATED);
    let body = json_body(single).await;
    assert_eq!(body["type"], "todo_action");
    assert_eq!(body["value"], "Single");

    let batch = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!([
                        {"type": "todo_action", "field": "title", "value": "First"},
                        {"type": "todo_action", "field": "title", "value": "Second"}
                    ])
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(batch.status(), StatusCode::CREATED);
    let body = json_body(batch).await;
    assert_eq!(body[0]["value"], "First");
    assert_eq!(body[1]["value"], "Second");
    assert!(body[0]["uuid"].as_str().unwrap().len() == 36);
}

#[tokio::test]
async fn maps_input_and_validation_failures_to_stable_http_errors() {
    let root = TempDir::new().unwrap();
    let app = build_router(todo_registry(root.path()), root.path()).unwrap();
    for (content_type, body, status, code, index) in [
        ("text/plain", "x", 415, "unsupported_content_type", None),
        ("application/json", "{", 400, "malformed_body", None),
        ("application/json", "[]", 422, "invalid_entity", None),
        (
            "application/json",
            r#"{"field":"unknown","value":"x"}"#,
            422,
            "no_matching_type",
            None,
        ),
        (
            "application/json",
            "[{\"type\":\"todo_action\",\"field\":\"unknown\",\"value\":\"x\"}]",
            422,
            "schema_validation_failed",
            Some(0),
        ),
    ] {
        let response = app
            .clone()
            .oneshot(
                Request::post("/api/forms")
                    .header("content-type", content_type)
                    .body(Body::from(body))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status().as_u16(), status);
        let body = json_body(response).await;
        assert_eq!(body["code"], code);
        if let Some(index) = index {
            assert_eq!(body["index"], index);
        }
    }
}

#[tokio::test]
async fn persists_implicit_matches_in_each_resource() {
    let root = TempDir::new().unwrap();
    let mut registry = todo_registry(root.path());
    let mut other = registry["todo_action"].clone();
    other.type_name = "other_action".into();
    other.resource_id = "archive".into();
    other.schema["properties"]["type"]["const"] = json!("other_action");
    registry.insert(other.type_name.clone(), other);
    let archive = common::provision_database(
        root.path(), "archive", "todos.sqlite",
        "CREATE TABLE todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT);",
    );
    let app = build_router(registry, root.path()).unwrap();
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"field":"title","value":"Routed"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let response = json_body(response).await;
    assert_eq!(response.as_array().unwrap().len(), 2);
    let todos = Connection::open(root.path().join("todos/todos.sqlite")).unwrap();
    for (resource, kind, db) in [
        ("archive", "other_action", archive),
        ("todos", "todo_action", todos),
    ] {
        let target = response
            .as_array()
            .unwrap()
            .iter()
            .find(|target| target["resourceId"] == resource)
            .unwrap();
        assert_eq!(target["entity"]["type"], kind);
        let (uuid, value): (String, String) = db
            .query_row("SELECT uuid, value FROM todo_events", [], |row| {
                Ok((row.get(0)?, row.get(1)?))
            })
            .unwrap();
        assert_eq!(target["entity"]["uuid"], uuid);
        assert_eq!(value, "Routed");
    }
}

#[tokio::test]
async fn returns_no_matching_type_when_a_write_check_rejects_the_only_target() {
    let root = TempDir::new().unwrap();
    let mut registry = todo_registry(root.path());
    registry.get_mut("todo_action").unwrap().write_check = Some("rejected".into());
    let db = common::provision_database(
        root.path(), "todos", "todos.sqlite",
        "CREATE VIEW rejected AS SELECT uuid, 'Rejected title' AS message FROM todo_events WHERE value = 'Blocked';",
    );
    let app = build_router(registry, root.path()).unwrap();
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    r#"{"type":"todo_action","field":"title","value":"Blocked"}"#,
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(json_body(response).await["code"], "no_matching_type");
    let count: i64 = db
        .query_row("SELECT count(*) FROM todo_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[tokio::test]
async fn returns_an_entity_when_only_one_of_two_write_checks_accepts() {
    let root = TempDir::new().unwrap();
    let mut registry = todo_registry(root.path());
    let original = registry.get_mut("todo_action").unwrap();
    original.write_check = Some("rejected".into());
    let mut other = original.clone();
    other.type_name = "other_action".into();
    other.table = "other_events".into();
    other.write_check = Some("rejected_other".into());
    other.schema["properties"]["type"]["const"] = json!("other_action");
    registry.insert(other.type_name.clone(), other);
    let db = common::provision_database(
        root.path(), "todos", "todos.sqlite",
        "CREATE TABLE other_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT);
         CREATE VIEW rejected AS SELECT uuid, 'Rejected title' AS message FROM todo_events WHERE value = 'Blocked';
         CREATE VIEW rejected_other AS SELECT uuid, 'Rejected title' AS message FROM other_events;",
    );
    let app = build_router(registry, root.path()).unwrap();
    for (value, status) in [
        ("Allowed", StatusCode::CREATED),
        ("Blocked", StatusCode::UNPROCESSABLE_ENTITY),
    ] {
        let response = app
            .clone()
            .oneshot(
                Request::post("/api/forms")
                    .header("content-type", "application/json")
                    .body(Body::from(
                        json!({"field": "title", "value": value}).to_string(),
                    ))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status(), status);
        let response = json_body(response).await;
        if status == StatusCode::CREATED {
            assert_eq!(response["type"], "todo_action");
            assert_eq!(response["value"], value);
        } else {
            assert_eq!(response["code"], "no_matching_type");
        }
    }
    let counts = db
        .query_row(
            "SELECT (SELECT count(*) FROM todo_events), (SELECT count(*) FROM other_events)",
            [],
            |row| Ok((row.get::<_, i64>(0)?, row.get::<_, i64>(1)?)),
        )
        .unwrap();
    assert_eq!(counts, (1, 0));
}

#[tokio::test]
async fn rolls_back_an_accepted_target_when_another_target_has_a_storage_error() {
    let root = TempDir::new().unwrap();
    let mut registry = todo_registry(root.path());
    let mut other = registry["todo_action"].clone();
    other.type_name = "other_action".into();
    other.resource_id = "zz_archive".into();
    other.schema["properties"]["type"]["const"] = json!("other_action");
    registry.insert(other.type_name.clone(), other);
    let broken = common::provision_database(
        root.path(), "zz_archive", "todos.sqlite",
        "CREATE TABLE todo_events (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, field TEXT NOT NULL, value TEXT);",
    );
    let app = build_router(registry, root.path()).unwrap();
    broken.execute_batch("DROP TABLE todo_events").unwrap();
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"field":"title","value":"Roll back"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::INTERNAL_SERVER_ERROR);
    assert_eq!(json_body(response).await["code"], "storage_unavailable");
    let todos = Connection::open(root.path().join("todos/todos.sqlite")).unwrap();
    let count: i64 = todos
        .query_row("SELECT count(*) FROM todo_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[tokio::test]
async fn routes_multipart_to_resources_with_the_same_explicit_type() {
    let root = TempDir::new().unwrap();
    let mut registry = spreadsheet_registry(root.path());
    let mut other = registry.remove("spreadsheet_import").unwrap();
    registry.insert("spreadsheets:spreadsheet_import".into(), other.clone());
    other.resource_id = "backup".into();
    registry.insert("backup:spreadsheet_import".into(), other);
    let backup = common::provision_database(
        root.path(), "backup", "spreadsheets.sqlite",
        "CREATE TABLE bank_imports (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, tables TEXT NOT NULL);",
    );
    let app = build_router(registry, root.path()).unwrap();
    let boundary = "explicit-multi-resource";
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body(
                    boundary,
                    "tables",
                    "stock.csv",
                    "text/csv",
                    b"name\r\nWidget\r\n",
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let response = json_body(response).await;
    assert_eq!(response.as_array().unwrap().len(), 2);
    let spreadsheets =
        Connection::open(root.path().join("spreadsheets/spreadsheets.sqlite")).unwrap();
    for (resource, db) in [("backup", backup), ("spreadsheets", spreadsheets)] {
        let target = response
            .as_array()
            .unwrap()
            .iter()
            .find(|target| target["resourceId"] == resource)
            .unwrap();
        assert_eq!(target["entity"]["type"], "spreadsheet_import");
        let (uuid, tables): (String, String) = db
            .query_row("SELECT uuid, tables FROM bank_imports", [], |row| {
                Ok((row.get(0)?, row.get(1)?))
            })
            .unwrap();
        let tables: Value = serde_json::from_str(&tables).unwrap();
        assert_eq!(tables["tables"][0]["rows"], json!([["Widget"]]));
        assert_eq!(target["entity"]["uuid"], uuid);
        assert_eq!(target["entity"]["tables"], tables);
    }
}

#[tokio::test]
async fn rejects_json_bodies_larger_than_one_mib() {
    let root = TempDir::new().unwrap();
    let app = build_router(todo_registry(root.path()), root.path()).unwrap();
    let response = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(" ".repeat(1024 * 1024 + 1)))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::PAYLOAD_TOO_LARGE);
    assert_eq!(json_body(response).await["code"], "body_too_large");
}

fn workbook_bytes() -> Vec<u8> {
    let mut workbook = Workbook::new();
    let transactions = workbook.add_worksheet();
    transactions.set_name("Transactions").unwrap();
    transactions.write_string(2, 2, "Date").unwrap();
    transactions.write_string(2, 3, "Description").unwrap();
    transactions.write_string(2, 4, "Amount").unwrap();
    transactions.write_string(3, 2, "2026-10-20").unwrap();
    transactions.write_string(3, 3, "Coffee").unwrap();
    transactions.write_number(3, 4, -4.5).unwrap();
    workbook.add_worksheet().set_name("Empty").unwrap();
    let account = workbook.add_worksheet();
    account.write_string(0, 0, "Field").unwrap();
    account.write_string(0, 1, "Value").unwrap();
    account.write_formula(0, 2, "=1+2").unwrap();
    workbook.save_to_buffer().unwrap()
}

fn multipart_body(
    boundary: &str,
    field_name: &str,
    file_name: &str,
    media_type: &str,
    contents: &[u8],
) -> Vec<u8> {
    multipart_body_for_type(
        boundary,
        "spreadsheet_import",
        field_name,
        file_name,
        media_type,
        contents,
    )
}

fn multipart_body_for_type(
    boundary: &str,
    type_name: &str,
    field_name: &str,
    file_name: &str,
    media_type: &str,
    contents: &[u8],
) -> Vec<u8> {
    multipart_body_for_type_with_fields(
        boundary,
        type_name,
        &[],
        field_name,
        file_name,
        media_type,
        contents,
    )
}

#[allow(clippy::too_many_arguments)]
fn multipart_body_for_type_with_fields(
    boundary: &str,
    type_name: &str,
    fields: &[(&str, &str)],
    field_name: &str,
    file_name: &str,
    media_type: &str,
    contents: &[u8],
) -> Vec<u8> {
    let mut body = format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"type\"\r\n\r\n{type_name}\r\n"
    )
    .into_bytes();
    for (name, value) in fields {
        body.extend_from_slice(
            format!(
                "--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"
            )
            .as_bytes(),
        );
    }
    body.extend_from_slice(
        format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{file_name}\"\r\n\
             Content-Type: {media_type}\r\n\r\n"
        )
        .as_bytes(),
    );
    body.extend_from_slice(contents);
    body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());
    body
}

fn native_pdf_with_content(content: &str) -> Vec<u8> {
    let objects = [
        "<< /Type /Catalog /Pages 2 0 R >>".to_owned(),
        "<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 600 800] >>".to_owned(),
        "<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
            .to_owned(),
        format!(
            "<< /Length {} >>\nstream\n{}\nendstream",
            content.len(),
            content
        ),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".to_owned(),
    ];
    let mut bytes = b"%PDF-1.4\n".to_vec();
    let mut offsets = vec![0];
    for (index, object) in objects.iter().enumerate() {
        offsets.push(bytes.len());
        bytes.extend_from_slice(format!("{} 0 obj\n{}\nendobj\n", index + 1, object).as_bytes());
    }
    let xref = bytes.len();
    bytes.extend_from_slice(format!("xref\n0 {}\n", offsets.len()).as_bytes());
    bytes.extend_from_slice(b"0000000000 65535 f \n");
    for offset in offsets.iter().skip(1) {
        bytes.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    bytes.extend_from_slice(
        format!(
            "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n",
            offsets.len()
        )
        .as_bytes(),
    );
    bytes
}

#[tokio::test]
async fn parses_pdf_layout_through_the_shared_parser() {
    let root = TempDir::new().unwrap();
    let app = build_router(pdf_registry(root.path()), root.path()).unwrap();
    let boundary = "datapath-pdf-boundary";
    let content = "BT /F1 12 Tf 1 0 0 1 50 750 Tm (  Id  ) Tj (   ) Tj [( ) 20 ( )] TJ ET 1 2 m";
    let bytes = native_pdf_with_content(content);
    let response = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body_for_type(
                    boundary,
                    "pdf_import",
                    "documents",
                    "statement.pdf",
                    "application/pdf",
                    &bytes,
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::CREATED);
    let body = json_body(response).await;
    assert_eq!(body["documents"]["layout"]["version"], 0);
    let layout = &body["documents"]["layout"];
    let tokens: Vec<_> = layout["observations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|observation| observation["text"].as_str().unwrap())
        .collect();
    assert_eq!(tokens, ["  Id  ", "   ", "  "]);
    let content_hex = content
        .as_bytes()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    assert_eq!(
        layout["source"]["pageContents"][0],
        json!({
            "page": 1, "encoding": "hex", "streams": [content_hex]
        })
    );
    use datapath_processing_core::{extract_file, FileDescriptor, ParsedFile};
    let ParsedFile::Pdf(expected) = extract_file(
        &bytes,
        FileDescriptor {
            name: "statement.pdf",
            media_type: "application/pdf",
        },
        bytes.len(),
    )
    .unwrap() else {
        panic!("expected PDF layout")
    };
    assert_eq!(*layout, serde_json::to_value(expected).unwrap());
    assert_eq!(body["documents"]["meta"]["fileName"], "statement.pdf");
    assert!(!root.path().join("incoming_files/uploads").exists());
}

#[tokio::test]
async fn parses_two_files_and_submits_one_entity() {
    let root = TempDir::new().unwrap();
    let mut registry = spreadsheet_registry(root.path());
    let entry = registry.get_mut("spreadsheet_import").unwrap();
    entry.schema["properties"]["label"] = json!({"type": "string"});
    common::provision_database(
        root.path(),
        "spreadsheets",
        "spreadsheets.sqlite",
        "ALTER TABLE bank_imports ADD COLUMN label TEXT",
    );
    let app = build_router(registry, root.path()).unwrap();
    let boundary = "bank-multi-file";
    let mut body = multipart_body_for_type_with_fields(
        boundary,
        "spreadsheet_import",
        &[("label", "two files")],
        "tables",
        "first.csv",
        "text/csv",
        b"Header\r\nFirst\r\n",
    );
    body.truncate(body.len() - format!("--{boundary}--\r\n").len());
    body.extend_from_slice(format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"tables\"; filename=\"second.csv\"\r\n\
         Content-Type: text/csv\r\n\r\nHeader\r\nSecond\r\n--{boundary}--\r\n",
    ).as_bytes());
    let submit = |body| {
        Request::post("/api/forms")
            .header(
                "content-type",
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(Body::from(body))
            .unwrap()
    };
    let malformed = String::from_utf8(body.clone())
        .unwrap()
        .replace("second.csv", "second.txt")
        .replace(
            "text/csv\r\n\r\nHeader\r\nSecond",
            "text/plain\r\n\r\nHeader\r\nSecond",
        );
    let response = app
        .clone()
        .oneshot(submit(malformed.into_bytes()))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::UNSUPPORTED_MEDIA_TYPE);
    let database = Connection::open(root.path().join("spreadsheets/spreadsheets.sqlite")).unwrap();
    let count = || {
        database
            .query_row("SELECT count(*) FROM bank_imports", [], |row| {
                row.get::<_, i64>(0)
            })
            .unwrap()
    };
    assert_eq!(count(), 0);
    assert!(!root.path().join("spreadsheets/uploads").exists());
    let response = app.oneshot(submit(body)).await.unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let response = json_body(response).await;
    assert_eq!(response["label"], "two files");
    assert_eq!(
        response["tables"][0]["tables"][0]["rows"],
        json!([["First"]])
    );
    assert_eq!(
        response["tables"][1]["tables"][0]["rows"],
        json!([["Second"]])
    );
    assert_eq!(count(), 1);
}

#[tokio::test]
async fn parses_all_xlsx_worksheets() {
    let root = TempDir::new().unwrap();
    let app = build_router(spreadsheet_registry(root.path()), root.path()).unwrap();
    let boundary = "datapath-boundary";
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body(
                    boundary,
                    "tables",
                    "statement.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    &workbook_bytes(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = json_body(response).await;
    let sheets = body["tables"]["tables"].as_array().unwrap();
    assert_eq!(sheets.len(), 3);
    assert_eq!(sheets[0]["name"], "Transactions");
    assert_eq!(sheets[0]["origin"], json!([2, 2]));
    assert_eq!(
        sheets[0]["rows"],
        json!([
            ["Date", "Description", "Amount"],
            ["2026-10-20", "Coffee", -4.5]
        ])
    );
    assert!(sheets[0].get("columns").is_none());
    assert_eq!(sheets[1]["name"], "Empty");
    assert_eq!(sheets[1]["rows"], json!([]));
    assert_eq!(sheets[2]["name"], "Sheet3");
    assert_eq!(sheets[2]["rows"], json!([["Field", "Value", 0.0]]));
    assert_eq!(
        sheets[2]["formulas"],
        json!([{"row": 0, "column": 2, "text": "1+2"}])
    );
    assert_eq!(body["tables"]["meta"]["fileName"], "statement.xlsx");
    assert!(!root.path().join("spreadsheets/uploads").exists());
}

#[tokio::test]
async fn retains_a_file_object_for_an_empty_workbook() {
    let root = TempDir::new().unwrap();
    let app = build_router(spreadsheet_registry(root.path()), root.path()).unwrap();
    let mut workbook = Workbook::new();
    workbook.add_worksheet();
    let media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    let boundary = "datapath-empty-workbook";
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body(
                    boundary,
                    "tables",
                    "empty.xlsx",
                    media_type,
                    &workbook.save_to_buffer().unwrap(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = json_body(response).await;
    assert_eq!(
        body["tables"]["meta"],
        json!({"fileName": "empty.xlsx", "mediaType": media_type})
    );
    assert_eq!(body["tables"]["tables"].as_array().unwrap().len(), 1);
    assert_eq!(body["tables"]["tables"][0]["rows"], json!([]));
    assert!(body["tables"]["tables"][0]["origin"].is_null());
}

#[tokio::test]
async fn parses_binary_xls_multipart_through_the_shared_processing_core() {
    let root = TempDir::new().unwrap();
    let app = build_router(spreadsheet_registry(root.path()), root.path()).unwrap();
    let boundary = "datapath-xls-boundary";
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body(
                    boundary,
                    "tables",
                    "statement.xls",
                    "application/vnd.ms-excel",
                    XLS_FIXTURE,
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::CREATED);
    let body = json_body(response).await;
    assert_eq!(
        body["tables"]["tables"][0]["rows"],
        json!([
            ["Date", "Description", "Amount", "Posted"],
            [{"type":"dateTime", "serial":46315.0, "components":[2026,10,20,0,0,0,0]}, "Coffee", -4.5, "TRUE"],
            [{"type":"dateTime", "serial":46316.0, "components":[2026,10,21,0,0,0,0]}, "Salary", 2500, "FALSE"]
        ])
    );
    assert_eq!(body["tables"]["meta"]["fileName"], "statement.xls");
    assert!(!root.path().join("spreadsheets/uploads").exists());
}

#[tokio::test]
async fn multipart_errors_do_not_store_originals() {
    let root = TempDir::new().unwrap();
    let app = build_router(spreadsheet_registry(root.path()), root.path()).unwrap();
    for (field, name, contents) in [
        ("tables", "statement.pdf", b"not a spreadsheet".as_slice()),
        ("unexpected", "statement.xlsx", workbook_bytes().as_slice()),
    ] {
        let boundary = format!("boundary-{field}");
        let response = app
            .clone()
            .oneshot(
                Request::post("/api/forms")
                    .header(
                        "content-type",
                        format!("multipart/form-data; boundary={boundary}"),
                    )
                    .body(Body::from(multipart_body(
                        &boundary,
                        field,
                        name,
                        "application/octet-stream",
                        contents,
                    )))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
        if field == "tables" {
            let error = json_body(response).await;
            assert_eq!(error["field"], "tables");
        }
    }
    assert!(!root.path().join("spreadsheets/uploads").exists());
    let database = Connection::open(root.path().join("spreadsheets/spreadsheets.sqlite")).unwrap();
    let count: i64 = database
        .query_row("select count(*) from bank_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[test]
fn loads_the_compiled_registry_file_used_by_the_runtime() {
    let root = TempDir::new().unwrap();
    let path = root.path().join("data-types.json");
    fs::write(
        &path,
        serde_json::to_vec(&todo_registry(root.path())).unwrap(),
    )
    .unwrap();

    let loaded = load_registry(&path).unwrap();

    assert_eq!(loaded["todo_action"].resource_id, "todos");
}

#[tokio::test]
async fn personal_budget_accepts_only_matching_statements_and_rolls_back_invalid_operations() {
    const VALID: &[u8] = include_bytes!("fixtures/budget-valid.xls");
    const NO_OPERATIONS: &[u8] = include_bytes!("fixtures/budget-empty.xls");
    const EXTRA_SHEET: &[u8] = include_bytes!("fixtures/budget-extra-sheet.xls");
    let resource = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../examples/ui-vega/.datapath/resources/personal_budget");
    let manifest: Value =
        serde_json::from_slice(&fs::read(resource.join("index.json")).unwrap()).unwrap();
    let data_type = &manifest["dataTypes"][0];
    let type_name = data_type["type"].as_str().unwrap();
    let table = data_type["table"].as_str().unwrap();
    let check = data_type["writeCheck"].as_str().unwrap();
    let schema = serde_json::from_slice(
        &fs::read(resource.join(data_type["schema"].as_str().unwrap())).unwrap(),
    )
    .unwrap();
    let storage_file = manifest["storage"]["path"].as_str().unwrap();
    let model = |name: &str| {
        let sql = fs::read_to_string(resource.join(format!("dbt/models/{name}.sql"))).unwrap();
        sql.lines().skip(1).collect::<Vec<_>>().join("\n")
    };
    let root = TempDir::new().unwrap();
    let db = common::provision_database(
        root.path(),
        "personal_budget",
        storage_file,
        &format!(
            "CREATE TABLE {table} ({}); CREATE VIEW {check} AS {};",
            model(table),
            model(check).replace(&format!("{{{{ ref('{table}') }}}}"), table),
        ),
    );
    let registry = HashMap::from([(
        type_name.into(),
        RegistryDataType {
            type_name: type_name.into(),
            table: table.into(),
            resource_id: "personal_budget".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: storage_file.into(),
            },
            write_check: Some(check.into()),
            schema,
        },
    )]);
    let app = build_router(registry, root.path()).unwrap();
    let boundary = "personal-budget-fixture";
    let submit = |bytes: &[u8]| {
        app.clone().oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body_for_type(
                    boundary,
                    type_name,
                    "file",
                    "fixture.xls",
                    "application/vnd.ms-excel",
                    bytes,
                )))
                .unwrap(),
        )
    };
    let replace = |original: &[u8], replacement: &[u8]| {
        assert_eq!(original.len(), replacement.len());
        let offset = VALID
            .windows(original.len())
            .position(|slice| slice == original)
            .unwrap();
        let mut bytes = VALID.to_vec();
        bytes[offset..offset + original.len()].copy_from_slice(replacement);
        bytes
    };

    let response = submit(VALID).await.unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let response = json_body(response).await;
    assert_eq!(
        response["file"]["tables"][0]["rows"]
            .as_array()
            .unwrap()
            .len(),
        12
    );
    let stored: String = db
        .query_row(&format!("SELECT file FROM {table}"), [], |row| row.get(0))
        .unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(&stored).unwrap(),
        response["file"]
    );

    let changed_header = replace(b"Debit", b"Total");
    for bytes in [XLS_FIXTURE, NO_OPERATIONS, EXTRA_SHEET, &changed_header] {
        let response = submit(bytes).await.unwrap();
        assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
        assert_eq!(
            json_body(response).await["code"],
            "schema_validation_failed"
        );
    }
    let invalid_date = replace(b"03.10.2026 08:15", b"31.02.2026 08:15");
    let response = submit(&invalid_date).await.unwrap();
    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(json_body(response).await["code"], "no_matching_type");
    let count: i64 = db
        .query_row(&format!("SELECT count(*) FROM {table}"), [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(count, 1);
}
