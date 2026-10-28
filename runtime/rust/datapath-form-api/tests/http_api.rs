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

fn todo_registry() -> DataTypeRegistry {
    HashMap::from([(
        "todo_action".into(),
        RegistryDataType {
            type_name: "todo_action".into(),
            table: "todo_events".into(),
            resource_id: "todos".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "todos.sqlite".into(),
                views: vec![],
            },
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

fn banking_registry() -> DataTypeRegistry {
    HashMap::from([(
        "bank_statement_import".into(),
        RegistryDataType {
            type_name: "bank_statement_import".into(),
            table: "bank_imports".into(),
            resource_id: "banking".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "banking.sqlite".into(),
                views: vec![],
            },
            schema: json!({
                "type": "object",
                "additionalProperties": false,
                "required": ["type", "tables"],
                "properties": {
                    "type": {"const": "bank_statement_import"},
                    "tables": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": ["name", "columns", "rows", "source"],
                            "properties": {
                                "name": {"type": "string"},
                                "columns": {"type": "array", "items": {"type": "string"}},
                                "rows": {"type": "array"},
                                "source": {
                                    "type": "object",
                                    "required": ["fileName", "storedAs", "mediaType"]
                                }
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
    let app = build_router(todo_registry(), root.path()).unwrap();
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
                    json!({"type": "todo_action", "field": "title", "value": "Single"}).to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(single.status(), StatusCode::OK);
    assert_eq!(json_body(single).await["value"], "Single");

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
    assert_eq!(batch.status(), StatusCode::OK);
    let body = json_body(batch).await;
    assert_eq!(body[0]["value"], "First");
    assert_eq!(body[1]["value"], "Second");
    assert!(body[0]["uuid"].as_str().unwrap().len() == 36);
}

#[tokio::test]
async fn maps_input_and_validation_failures_to_stable_http_errors() {
    let root = TempDir::new().unwrap();
    let app = build_router(todo_registry(), root.path()).unwrap();
    for (content_type, body, status, code, index) in [
        ("text/plain", "x", 415, "unsupported_content_type", None),
        ("application/json", "{", 400, "malformed_body", None),
        ("application/json", "[]", 422, "invalid_entity", None),
        (
            "application/json",
            "[{\"type\":\"todo_action\",\"field\":\"unknown\",\"value\":\"x\"}]",
            422,
            "invalid_entity",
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
async fn rejects_json_bodies_larger_than_one_mib() {
    let root = TempDir::new().unwrap();
    let app = build_router(todo_registry(), root.path()).unwrap();
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(" ".repeat(1024 * 1024 + 1)))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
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
    let account = workbook.add_worksheet();
    account.write_string(0, 0, "Field").unwrap();
    account.write_string(0, 1, "Value").unwrap();
    account.write_string(1, 0, "Currency").unwrap();
    account.write_string(1, 1, "EUR").unwrap();
    workbook.save_to_buffer().unwrap()
}

fn multipart_body(
    boundary: &str,
    field_name: &str,
    file_name: &str,
    media_type: &str,
    contents: &[u8],
) -> Vec<u8> {
    let mut body = format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"type\"\r\n\r\nbank_statement_import\r\n\
         --{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{file_name}\"\r\n\
         Content-Type: {media_type}\r\n\r\n"
    )
    .into_bytes();
    body.extend_from_slice(contents);
    body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());
    body
}

#[tokio::test]
async fn parses_xlsx_multipart_and_stores_the_original_after_validation() {
    let root = TempDir::new().unwrap();
    let app = build_router(banking_registry(), root.path()).unwrap();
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
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["tables"][0]["name"], "Transactions");
    assert_eq!(
        body["tables"][0]["columns"],
        json!(["Date", "Description", "Amount"])
    );
    assert_eq!(
        body["tables"][0]["rows"][0],
        json!(["2026-10-20", "Coffee", -4.5])
    );
    assert_eq!(body["tables"][1]["name"], "Sheet2");
    let stored_as = body["tables"][0]["source"]["storedAs"].as_str().unwrap();
    assert!(root.path().join("banking").join(stored_as).is_file());
}

#[tokio::test]
async fn multipart_errors_do_not_store_originals() {
    let root = TempDir::new().unwrap();
    let app = build_router(banking_registry(), root.path()).unwrap();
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
        assert!(response.status().is_client_error());
    }
    assert!(!root.path().join("banking/uploads").exists());
    let database = Connection::open(root.path().join("banking/banking.sqlite")).unwrap();
    let count: i64 = database
        .query_row("select count(*) from bank_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[test]
fn loads_the_compiled_registry_file_used_by_the_runtime() {
    let root = TempDir::new().unwrap();
    let path = root.path().join("data-types.json");
    fs::write(&path, serde_json::to_vec(&todo_registry()).unwrap()).unwrap();

    let loaded = load_registry(&path).unwrap();

    assert_eq!(loaded["todo_action"].resource_id, "todos");
}
