mod common;

use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

use axum::body::{to_bytes, Body};
use axum::http::{Request, StatusCode};
use datapath_extract::FormatRegistry;
use datapath_form_api::{
    build_router, build_router_with_contract_pipeline, build_router_with_processing,
    build_router_with_processing_registries, load_contract_assertion_registry,
    load_contract_mapping_registry, load_extraction_registry, load_registry,
    load_semantic_registry, load_stable_contract_registry, resume_form_job_with_contracts,
    run_form_worker_once, ContractPipelineRegistries, DataTypeRegistry, RegistryDataType,
    RegistrySourceInstanceBinding, RegistryStorage,
};
use datapath_form_core::FormRuntime;
use datapath_processing_core::{DomainStage, FileQueue, JobState, WorkerRun};
use rusqlite::Connection;
use rust_xlsxwriter::Workbook;
use serde_json::{json, Value};
use tempfile::TempDir;
use tower::ServiceExt;

const XLS_FIXTURE: &[u8] =
    include_bytes!("../../datapath-processing-core/tests/fixtures/biff-statement-source.xls");

fn banking_resource() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../../examples/ui-vega/.datapath/resources/banking")
}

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
            source_instance: None,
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

fn banking_registry(root: &std::path::Path) -> DataTypeRegistry {
    common::provision_database(root, "banking", "banking.sqlite",
        "CREATE TABLE IF NOT EXISTS bank_imports (uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, tables TEXT NOT NULL);",
    );
    HashMap::from([(
        "bank_statement_import".into(),
        RegistryDataType {
            type_name: "bank_statement_import".into(),
            table: "bank_imports".into(),
            resource_id: "banking".into(),
            storage: RegistryStorage {
                driver: "sqlite".into(),
                path: "banking.sqlite".into(),
            },
            write_check: None,
            source_instance: None,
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

#[test]
fn banking_xls_format_extracts_synthetic_debit_and_credit_rows() {
    let resource = banking_resource();
    let format = fs::read_to_string(resource.join("formats/transactions-xls.yaml")).unwrap();
    let schema: Value = serde_json::from_slice(
        &fs::read(resource.join("schemas/bank-transaction-row.schema.json")).unwrap(),
    )
    .unwrap();
    let mut formats = FormatRegistry::new();
    formats.register_yaml(&format, Some(schema)).unwrap();
    let headers = vec![
        "Transactions".into(),
        "column_2".into(),
        "column_3".into(),
        "column_4".into(),
        "column_5".into(),
        "column_6".into(),
        "column_7".into(),
        "column_8".into(),
    ];
    let table = datapath_extract::TableInput {
        physical_rows: vec![
            json!(["Client details"]).as_array().unwrap().clone(),
            json!(["Account holder", "Synthetic person"])
                .as_array()
                .unwrap()
                .clone(),
            json!(["Client number", "0000"]).as_array().unwrap().clone(),
            json!(["Transaction date: synthetic range"])
                .as_array()
                .unwrap()
                .clone(),
            json!(["Transaction date", "Type"])
                .as_array()
                .unwrap()
                .clone(),
            json!([
                "Дата на трансакцията",
                "Вид",
                "Описание",
                "Детайли",
                "Дебит",
                null,
                "Кредит",
                null
            ])
            .as_array()
            .unwrap()
            .clone(),
            json!([null, null, null, null, "Сума", "Валута", "Сума", "Валута"])
                .as_array()
                .unwrap()
                .clone(),
            json!([
                "30.10.2026 06:46",
                "POS Payment",
                "Synthetic merchant",
                "Synthetic details",
                2.0,
                "EUR",
                null,
                null
            ])
            .as_array()
            .unwrap()
            .clone(),
            json!([
                "31.10.2026 07:00",
                "Incoming transfer",
                "Synthetic sender",
                "Synthetic details",
                null,
                null,
                10.0,
                "EUR"
            ])
            .as_array()
            .unwrap()
            .clone(),
        ],
    };

    let result = formats.extract_table(&headers, &table);

    assert_eq!(
        result.resolution.status,
        datapath_extract::RegistryStatus::Matched
    );
    let extraction = result.extraction.unwrap();
    assert_eq!(
        extraction.status, "accepted",
        "{:?}",
        extraction.diagnostics
    );
    assert_eq!(extraction.records.len(), 2);
    assert_eq!(extraction.records[0]["debit"], 2.0);
    assert_eq!(extraction.records[0]["debitCurrency"], "EUR");
    assert_eq!(extraction.records[1]["credit"], 10.0);
    assert_eq!(extraction.records[1]["creditCurrency"], "EUR");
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
            source_instance: None,
            schema: json!({
                "type": "object",
                "additionalProperties": false,
                "required": ["type", "documents"],
                "properties": {
                    "type": {"const": "pdf_import"},
                    "documents": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": ["layout", "source"],
                            "properties": {
                                "layout": {
                                    "type": "object",
                                    "required": ["version", "source", "pages", "observations", "tables"]
                                },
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

fn extracted_pdf_registry(root: &std::path::Path) -> DataTypeRegistry {
    common::provision_database(
        root,
        "incoming_files",
        "incoming-files.sqlite",
        "CREATE TABLE IF NOT EXISTS pdf_imports (
            uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL, documents TEXT NOT NULL,
            source_instance_id TEXT, provider_id TEXT, subject_id TEXT
         );
         CREATE TABLE IF NOT EXISTS file_source_instances (
            uuid TEXT PRIMARY KEY NOT NULL, created_at TEXT NOT NULL,
            name TEXT NOT NULL, provider_id TEXT NOT NULL, subject_id TEXT NOT NULL
         );",
    );
    HashMap::from([
        (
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
                source_instance: Some(RegistrySourceInstanceBinding {
                    type_name: "file_source_instance".into(),
                    id_field: "source_instance_id".into(),
                    snapshot_fields: HashMap::from([
                        ("provider_id".into(), "provider_id".into()),
                        ("subject_id".into(), "subject_id".into()),
                    ]),
                }),
                schema: json!({
                    "type": "object",
                    "additionalProperties": false,
                    "required": ["type", "documents"],
                    "properties": {
                        "type": {"const": "pdf_import"},
                        "source_instance_id": {"type": "string", "format": "uuid"},
                        "provider_id": {"type": "string", "minLength": 1},
                        "subject_id": {"type": "string", "minLength": 1},
                        "documents": {"type": "array"}
                    }
                }),
            },
        ),
        (
            "file_source_instance".into(),
            RegistryDataType {
                type_name: "file_source_instance".into(),
                table: "file_source_instances".into(),
                resource_id: "incoming_files".into(),
                storage: RegistryStorage {
                    driver: "sqlite".into(),
                    path: "incoming-files.sqlite".into(),
                },
                write_check: None,
                source_instance: None,
                schema: json!({
                    "type": "object",
                    "additionalProperties": false,
                    "required": ["type", "name", "provider_id", "subject_id"],
                    "properties": {
                        "type": {"const": "file_source_instance"},
                        "name": {"type": "string"},
                        "provider_id": {"type": "string"},
                        "subject_id": {"type": "string"}
                    }
                }),
            },
        ),
    ])
}

const SIMPLE_PDF_FORMAT: &str = r#"version: 0
id: simple-pdf
formatVersion: 1.0.0
input: {accepts: [pdf]}
layout:
  columns:
    - {id: id, index: 0, header: {text: Id}}
    - {id: title, index: 1, header: {text: Title}}
  physicalRows:
    source: document
    strategy: baseline-clusters
    tolerance: 0.01
records:
  source: physicalRows
  group:
    startWhen: {column: id, matches: {type: text}}
    continueWhile: {column: id, empty: true}
  fields:
    id: {select: {item: primary, column: id}, parse: text, required: true}
output: {mode: records, schema: {file: output.json}}
"#;

fn known_pdf_formats() -> FormatRegistry {
    let mut registry = FormatRegistry::new();
    registry
        .register_yaml(SIMPLE_PDF_FORMAT, Some(json!({"type": "array"})))
        .unwrap();
    registry
}

fn known_spreadsheet_formats() -> FormatRegistry {
    let mut registry = FormatRegistry::new();
    registry
        .register_yaml(
            r#"version: 0
id: spreadsheet-statement
formatVersion: 1.0.0
input: {accepts: [table-ir]}
layout:
  columns:
    - {id: date, index: 0, header: {text: Date}}
    - {id: description, index: 1, header: {text: Description}}
    - {id: amount, index: 2, header: {text: Amount}}
records:
  source: physicalRows
  group:
    startWhen: {column: date, matches: {type: text}}
    continueWhile: {column: date, empty: true}
  fields:
    date: {select: {item: primary, column: date}, parse: text, required: true}
    description: {select: {item: primary, column: description}, parse: text}
    amount: {select: {item: primary, column: amount}, parse: money}
output: {mode: records, schema: {file: output.json}}
"#,
            Some(json!({"type": "array"})),
        )
        .unwrap();
    registry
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
    let app = build_router(todo_registry(root.path()), root.path()).unwrap();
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
    multipart_body_for_type(
        boundary,
        "bank_statement_import",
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

fn native_text_pdf() -> Vec<u8> {
    let content = "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj 150 0 Td (Title) Tj ET";
    native_pdf_with_content(content)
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
async fn parses_pdf_through_processing_core_and_stores_after_validation() {
    let root = TempDir::new().unwrap();
    let app = build_router(pdf_registry(root.path()), root.path()).unwrap();
    let boundary = "datapath-pdf-boundary";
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
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["documents"][0]["layout"]["version"], 0);
    assert_eq!(
        body["documents"][0]["layout"]["observations"][0]["text"],
        "Id"
    );
    let stored_as = body["documents"][0]["source"]["storedAs"].as_str().unwrap();
    assert!(stored_as.ends_with(".pdf"));
    assert!(root.path().join("incoming_files").join(stored_as).is_file());
}

#[tokio::test]
async fn known_pdf_is_matched_extracted_and_persisted_synchronously() {
    let root = TempDir::new().unwrap();
    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_pdf_formats(),
    )
    .unwrap();
    let boundary = "known-pdf";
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
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["documents"], json!([]));
    assert!(root.path().join("incoming_files/uploads").is_dir());
    let database = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    let (stage, artifact_count): (String, i64) = database
        .query_row(
            "select j.domain_stage, count(a.kind)\n             from processing_jobs j\n             left join processing_artifacts a on a.job_id = j.id\n             group by j.id, j.domain_stage",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    assert_eq!(stage, "completed");
    assert_eq!(artifact_count, 5);
    let envelope: String = database
        .query_row(
            "select payload_json from processing_artifacts\n             where kind = 'submission_envelope' and version = 'v1'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    let envelope: Value = serde_json::from_str(&envelope).unwrap();
    assert_eq!(envelope["type"], "pdf_import");
    assert_eq!(envelope["fileField"], "documents");

    let repeated = app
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
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(repeated.status(), StatusCode::OK);
    assert_eq!(json_body(repeated).await, body);
    let form_database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let count: i64 = form_database
        .query_row("select count(*) from pdf_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 1);
}

#[tokio::test]
async fn attention_endpoint_is_read_only_safe_and_distinguishes_unavailable() {
    let root = TempDir::new().unwrap();
    let unavailable = build_router(extracted_pdf_registry(root.path()), root.path()).unwrap();
    let response = unavailable
        .oneshot(
            Request::get("/api/processing/attention")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);

    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        FormatRegistry::new(),
    )
    .unwrap();
    let empty = app
        .clone()
        .oneshot(
            Request::get("/api/processing/attention")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(empty.status(), StatusCode::OK);
    assert!(json_body(empty).await["items"]
        .as_array()
        .unwrap()
        .is_empty());

    let boundary = "attention-pdf";
    let upload = app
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
                    "Roman Salary.pdf",
                    "application/pdf",
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(upload.status(), StatusCode::ACCEPTED);

    let response = app
        .oneshot(
            Request::get("/api/processing/attention")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["status"], "ok");
    assert_eq!(body["items"].as_array().unwrap().len(), 1);
    assert_eq!(body["items"][0]["stage"], "needs_agent");
    assert_eq!(body["items"][0]["mediaType"], "application/pdf");
    assert_eq!(body["items"][0]["diagnosticCode"], "unknown_format");
    assert_eq!(body["items"][0]["revision"].as_str().unwrap().len(), 64);
    let encoded = body.to_string();
    assert!(!encoded.contains("Roman"));
    assert!(!encoded.contains("observations"));
}

#[tokio::test]
async fn selected_attention_context_exposes_only_authoring_artifacts_read_only() {
    let root = TempDir::new().unwrap();
    let unavailable = build_router(extracted_pdf_registry(root.path()), root.path()).unwrap();
    let response = unavailable
        .oneshot(
            Request::get("/api/processing/context?jobId=00000000-0000-0000-0000-000000000000")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);

    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        FormatRegistry::new(),
    )
    .unwrap();
    let boundary = "context-pdf";
    let upload = app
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
                    "Roman Salary.pdf",
                    "application/pdf",
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(upload.status(), StatusCode::ACCEPTED);
    let job_id = json_body(upload).await["jobId"]
        .as_str()
        .unwrap()
        .to_owned();

    let response = app
        .clone()
        .oneshot(
            Request::get(format!("/api/processing/context?jobId={job_id}"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["job"]["jobId"], job_id);
    assert_eq!(body["job"]["stage"], "needs_agent");
    assert!(body["artifacts"]["extractedDataset"].is_object());
    assert!(body["artifacts"]["semanticResolution"].is_object());
    assert!(body["artifacts"]["submissionEnvelope"].is_object());
    let encoded = body.to_string();
    assert!(!encoded.contains("Roman Salary.pdf"));
    assert!(!encoded.contains("relative_path"));
    assert!(!encoded.contains("sha256"));
    assert!(!encoded.contains("publication_result"));

    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let before = queue.get(&job_id).unwrap().unwrap();
    assert_eq!(before.domain_stage, DomainStage::NeedsAgent);
    queue
        .transition_domain_stage(
            &job_id,
            DomainStage::NeedsAgent,
            DomainStage::Matching,
            5_000,
        )
        .unwrap();
    queue
        .put_artifact(
            &job_id,
            "mapping_resolution",
            "v1",
            &json!({
                "status": "needs_confirmation",
                "candidates": [{
                    "diagnostics": [{"code": "SUBJECT_REQUIRED", "message": "Choose owner"}],
                    "sha256": "must-be-sanitized"
                }]
            }),
            5_110,
        )
        .unwrap();
    let response = app
        .clone()
        .oneshot(
            Request::get(format!("/api/processing/context?jobId={job_id}"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);

    queue
        .transition_domain_stage(
            &job_id,
            DomainStage::Matching,
            DomainStage::NeedsInput,
            5_100,
        )
        .unwrap();
    let response = app
        .clone()
        .oneshot(
            Request::get(format!("/api/processing/context?jobId={job_id}"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["job"]["stage"], "needs_input");
    assert_eq!(
        body["artifacts"]["mappingResolution"]["status"],
        "needs_confirmation"
    );
    assert_eq!(
        body["artifacts"]["mappingResolution"]["candidates"][0]["sha256"],
        Value::Null
    );

    let response = app
        .oneshot(
            Request::get("/api/processing/context?jobId=00000000-0000-0000-0000-000000000000")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn rejects_a_multi_file_bank_form_before_adopting_any_file() {
    let root = TempDir::new().unwrap();
    let app = build_router_with_processing(
        banking_registry(root.path()),
        root.path(),
        FormatRegistry::new(),
    )
    .unwrap();
    let boundary = "bank-multi-file";
    let mut body = multipart_body(
        boundary,
        "tables",
        "first.pdf",
        "application/pdf",
        &native_text_pdf(),
    );
    body.truncate(body.len() - format!("--{boundary}--\r\n").len());
    body.extend_from_slice(format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"tables\"; filename=\"second.csv\"\r\n\
         Content-Type: text/csv\r\n\r\nHeader\r\nValue\r\n--{boundary}--\r\n",
    ).as_bytes());
    let response = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(body))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert_eq!(
        json_body(response).await["code"],
        "multiple_statement_files"
    );
    let response = app
        .oneshot(
            Request::get("/api/processing/uploads?resourceId=banking")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(json_body(response).await["items"], json!([]));
}

#[tokio::test]
async fn unknown_pdf_is_queued_and_repeated_content_is_idempotent() {
    let root = TempDir::new().unwrap();
    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        FormatRegistry::new(),
    )
    .unwrap();
    let request = |boundary: &str| {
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
                &native_text_pdf(),
            )))
            .unwrap()
    };

    let first = app.clone().oneshot(request("unknown-one")).await.unwrap();
    assert_eq!(first.status(), StatusCode::ACCEPTED);
    let first = json_body(first).await;
    assert_eq!(first["status"], "queued");
    assert_eq!(first["resolution"], "unknown_format");

    let second = app.oneshot(request("unknown-two")).await.unwrap();
    assert_eq!(second.status(), StatusCode::ACCEPTED);
    assert_eq!(json_body(second).await["jobId"], first["jobId"]);
    let database = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    let count: i64 = database
        .query_row("select count(*) from processing_jobs", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 1);
    let (stage, dataset_count): (String, i64) = database
        .query_row(
            "select j.domain_stage, count(a.kind)\n             from processing_jobs j\n             left join processing_artifacts a\n               on a.job_id = j.id and a.kind = 'extracted_dataset'\n             group by j.id, j.domain_stage",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    assert_eq!(stage, "needs_agent");
    assert_eq!(dataset_count, 1);
}

#[tokio::test]
async fn ambiguous_pdf_is_queued_with_candidates() {
    let root = TempDir::new().unwrap();
    let mut formats = known_pdf_formats();
    formats
        .register_yaml(
            &SIMPLE_PDF_FORMAT.replace("id: simple-pdf", "id: simple-pdf-copy"),
            Some(json!({"type": "array"})),
        )
        .unwrap();
    let app =
        build_router_with_processing(extracted_pdf_registry(root.path()), root.path(), formats)
            .unwrap();
    let boundary = "ambiguous-pdf";
    let response = app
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
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::ACCEPTED);
    let body = json_body(response).await;
    assert_eq!(body["resolution"], "ambiguous_format");
    assert_eq!(body["candidates"].as_array().unwrap().len(), 2);
}

#[tokio::test]
async fn matched_output_schema_rejection_persists_nothing() {
    let root = TempDir::new().unwrap();
    let mut formats = FormatRegistry::new();
    formats
        .register_yaml(
            SIMPLE_PDF_FORMAT,
            Some(json!({"type": "array", "minItems": 1})),
        )
        .unwrap();
    let app =
        build_router_with_processing(extracted_pdf_registry(root.path()), root.path(), formats)
            .unwrap();
    let boundary = "rejected-known-pdf";
    let response = app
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
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(json_body(response).await["code"], "extraction_rejected");
    assert!(!root.path().join("incoming_files/uploads").exists());
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let count: i64 = database
        .query_row("select count(*) from pdf_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[tokio::test]
async fn pdf_validation_failure_does_not_store_the_original() {
    let root = TempDir::new().unwrap();
    let app = build_router(pdf_registry(root.path()), root.path()).unwrap();
    let boundary = "datapath-invalid-pdf-field";
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header(
                    "content-type",
                    format!("multipart/form-data; boundary={boundary}"),
                )
                .body(Body::from(multipart_body_for_type(
                    boundary,
                    "pdf_import",
                    "unexpected",
                    "statement.pdf",
                    "application/pdf",
                    &native_text_pdf(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    assert!(!root.path().join("incoming_files/uploads").exists());
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let count: i64 = database
        .query_row("select count(*) from pdf_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, 0);
}

#[tokio::test]
async fn parses_xlsx_multipart_and_stores_the_original_after_validation() {
    let root = TempDir::new().unwrap();
    let app = build_router(banking_registry(root.path()), root.path()).unwrap();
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
async fn known_xlsx_table_is_matched_extracted_and_persisted_synchronously() {
    let root = TempDir::new().unwrap();
    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_spreadsheet_formats(),
    )
    .unwrap();
    let boundary = "known-xlsx";
    let response = app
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
    assert_eq!(body["documents"][0]["description"], "Coffee");
    assert_eq!(body["documents"][0]["amount"], -4.5);
    assert!(root.path().join("incoming_files/uploads").is_dir());
}

#[tokio::test]
async fn multipart_resolves_source_snapshot_and_rejects_unknown_or_conflicting_identity() {
    let root = TempDir::new().unwrap();
    let app = build_router_with_processing(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_spreadsheet_formats(),
    )
    .unwrap();
    let source = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "type": "file_source_instance",
                        "name": "Primary bank",
                        "provider_id": "bank-a",
                        "subject_id": "roman"
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let source_id = json_body(source).await["uuid"].as_str().unwrap().to_owned();
    let second_source = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "type": "file_source_instance",
                        "name": "Family bank",
                        "provider_id": "bank-a",
                        "subject_id": "wife"
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let second_source_id = json_body(second_source).await["uuid"]
        .as_str()
        .unwrap()
        .to_owned();
    let upload = |boundary: &str, fields: &[(&str, &str)]| {
        Request::post("/api/forms")
            .header(
                "content-type",
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(Body::from(multipart_body_for_type_with_fields(
                boundary,
                "pdf_import",
                fields,
                "documents",
                "statement.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                &workbook_bytes(),
            )))
            .unwrap()
    };

    let unknown_id = "d8b5a75f-8ce3-4c9d-8944-bcae2933ff21";
    let unknown = app
        .clone()
        .oneshot(upload(
            "unknown-source",
            &[("source_instance_id", unknown_id)],
        ))
        .await
        .unwrap();
    assert_eq!(unknown.status(), StatusCode::UNPROCESSABLE_ENTITY);

    let conflict = app
        .clone()
        .oneshot(upload(
            "conflicting-source",
            &[
                ("source_instance_id", &source_id),
                ("provider_id", "forged-provider"),
            ],
        ))
        .await
        .unwrap();
    assert_eq!(conflict.status(), StatusCode::UNPROCESSABLE_ENTITY);

    let json_conflict = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "type": "pdf_import",
                        "source_instance_id": source_id,
                        "provider_id": "forged-provider",
                        "subject_id": "roman",
                        "documents": []
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(json_conflict.status(), StatusCode::UNPROCESSABLE_ENTITY);

    let accepted = app
        .clone()
        .oneshot(upload(
            "known-source",
            &[("source_instance_id", &source_id)],
        ))
        .await
        .unwrap();
    assert_eq!(accepted.status(), StatusCode::OK);
    let second = app
        .oneshot(upload(
            "second-known-source",
            &[("source_instance_id", &second_source_id)],
        ))
        .await
        .unwrap();
    assert_eq!(second.status(), StatusCode::OK);
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let mut statement = database
        .prepare(
            "select source_instance_id, provider_id, subject_id from pdf_imports order by subject_id",
        )
        .unwrap();
    let snapshots = statement
        .query_map([], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
            ))
        })
        .unwrap()
        .collect::<Result<Vec<_>, _>>()
        .unwrap();
    assert_eq!(
        snapshots,
        vec![
            (source_id, "bank-a".into(), "roman".into()),
            (second_source_id, "bank-a".into(), "wife".into()),
        ]
    );
}

#[tokio::test]
async fn extraction_match_does_not_bypass_the_semantic_registry() {
    let root = TempDir::new().unwrap();
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1,
        "formats": []
    }))
    .unwrap();
    let app = build_router_with_processing_registries(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_spreadsheet_formats(),
        semantics,
    )
    .unwrap();
    let boundary = "semantic-no-match";
    let response = app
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
                    "statement.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    &workbook_bytes(),
                )))
                .unwrap(),
        )
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let database = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    let (stage, publication_count): (String, i64) = database
        .query_row(
            "select j.domain_stage, count(a.kind)\n             from processing_jobs j\n             left join processing_artifacts a\n               on a.job_id = j.id and a.kind = 'publication_result'\n             group by j.id, j.domain_stage",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    assert_eq!(stage, "needs_agent");
    assert_eq!(publication_count, 0);
}

#[tokio::test]
async fn resume_endpoint_rechecks_revision_and_replays_the_selected_job() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "incoming_files",
            "pdf_import:documents",
            "statement.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            &workbook_bytes(),
            1_000,
        )
        .unwrap();
    queue.put_artifact(&job.id, "submission_envelope", "v1", &json!({
        "version": 1, "type": "pdf_import", "fileField": "documents",
        "fields": {"type": "pdf_import"}, "source": {"mediaType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    }), 1_001).unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            1_100,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Extracting,
            DomainStage::Matching,
            1_200,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Matching,
            DomainStage::NeedsAgent,
            1_300,
        )
        .unwrap();
    let revision = queue.attention_items().unwrap()[0].revision.clone();
    drop(queue);
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1, "formats": [{"id": "spreadsheet-statement", "version": "1.0.0", "tables": [{
            "role": "transactions", "min": 1, "max": 2, "schema": {"type": "object"}
        }]}]
    }))
    .unwrap();
    let app = build_router_with_processing_registries(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_spreadsheet_formats(),
        semantics,
    )
    .unwrap();
    let source_response = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "type": "file_source_instance",
                        "name": "Primary bank",
                        "provider_id": "bank-a",
                        "subject_id": "roman"
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(source_response.status(), StatusCode::OK);
    let source_id = json_body(source_response).await["uuid"]
        .as_str()
        .unwrap()
        .to_owned();
    let request = |revision: &str, source_instance_id: &str| {
        Request::post("/api/processing/resume")
            .header("content-type", "application/json")
            .body(Body::from(
                json!({
                    "jobId": job.id,
                    "revision": revision,
                    "sourceInstanceId": source_instance_id
                })
                .to_string(),
            ))
            .unwrap()
    };

    let unknown = app
        .clone()
        .oneshot(request(&revision, "d8b5a75f-8ce3-4c9d-8944-bcae2933ff21"))
        .await
        .unwrap();
    assert_eq!(unknown.status(), StatusCode::UNPROCESSABLE_ENTITY);
    let stale = app
        .clone()
        .oneshot(request("stale", &source_id))
        .await
        .unwrap();
    assert_eq!(stale.status(), StatusCode::CONFLICT);
    let resumed = app.oneshot(request(&revision, &source_id)).await.unwrap();
    let status = resumed.status();
    let body = json_body(resumed).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["status"], "completed");
    assert_eq!(body["jobId"], job.id);
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let source: (String, String, String) = database
        .query_row(
            "select source_instance_id, provider_id, subject_id from pdf_imports",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .unwrap();
    assert_eq!(source.0, source_id);
    assert_eq!(source.1, "bank-a");
    assert_eq!(source.2, "roman");
}

#[tokio::test]
async fn resolved_source_replays_equivalent_multipart_from_completed_canonical_job() {
    let root = TempDir::new().unwrap();
    let registry = extracted_pdf_registry(root.path());
    provision_spreadsheet_views(root.path());
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1, "formats": [{"id": "spreadsheet-statement", "version": "1.0.0", "tables": [{
            "role": "transactions", "min": 1, "max": 2, "schema": {"type": "object"}
        }]}]
    }))
    .unwrap();
    let mappings = datapath_data_contracts::ContractMappingRegistry::from_value(json!({
        "version": 1, "mappings": [{
            "resourceId": "incoming_files", "id": "spreadsheet_transactions", "version": "1",
            "status": "needs_confirmation", "sourceFormat": {"id": "spreadsheet-statement", "version": "1.0.0"},
            "targetContract": {"id": "transactions", "version": "v1"},
            "view": "spreadsheet_transactions_v1", "confidence": 1.0,
            "fields": [{"target": "value", "sources": ["amount"], "expression": "amount", "conversion": "signed"}],
            "assumptions": [], "diagnostics": [
                {"code": "SUBJECT_REQUIRED", "message": "Choose owner"},
                {"code": "PROVIDER_REQUIRED", "message": "Choose provider"}
            ]
        }]
    }))
    .unwrap();
    let contracts = datapath_data_contracts::StableContractRegistry::from_value(json!({
        "version": 1, "contracts": [{"id": "transactions", "version": "v1", "schema": serde_json::from_str::<Value>(datapath_data_contracts::TRANSACTION_V1_SCHEMA).unwrap()}]
    }))
    .unwrap();
    let assertion_root = TempDir::new().unwrap();
    let assertion_path = assertion_root.path().join("assertions.json");
    fs::write(
        &assertion_path,
        json!({"version": 1, "sets": [{
            "resourceId": "incoming_files", "id": "spreadsheet_transactions_v1",
            "declaration": {"version": 1, "dialect": "sqlite", "view": "spreadsheet_transactions_v1", "assertions": [
                {"id": "key_present", "type": "non_null", "column": "unique_key"},
                {"id": "key_unique", "type": "unique", "columns": ["unique_key"], "scope": ["provider_id", "subject_id"]}
            ]}
        }]}).to_string(),
    )
    .unwrap();
    let registries = ContractPipelineRegistries::new(
        mappings,
        contracts,
        load_contract_assertion_registry(&assertion_path).unwrap(),
    )
    .with_storage(root.path(), &registry)
    .unwrap();
    let contents = workbook_bytes();
    let unknown_app =
        build_router_with_processing(registry.clone(), root.path(), FormatRegistry::new()).unwrap();
    let upload = |boundary: &str, source_id: Option<&str>| {
        let fields = source_id
            .map(|value| vec![("source_instance_id", value)])
            .unwrap_or_default();
        Request::post("/api/forms")
            .header(
                "content-type",
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(Body::from(multipart_body_for_type_with_fields(
                boundary,
                "pdf_import",
                &fields,
                "documents",
                "statement.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                &contents,
            )))
            .unwrap()
    };

    let first = unknown_app.oneshot(upload("first", None)).await.unwrap();
    assert_eq!(first.status(), StatusCode::ACCEPTED);
    let first = json_body(first).await;
    assert_eq!(first["resolution"], "unknown_format");
    let job_id = first["jobId"].as_str().unwrap().to_owned();
    let app = build_router_with_contract_pipeline(
        registry,
        root.path(),
        known_spreadsheet_formats(),
        semantics,
        registries,
    )
    .unwrap();
    let context = app
        .clone()
        .oneshot(
            Request::get(format!("/api/processing/context?jobId={job_id}"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let unknown_revision = json_body(context).await["job"]["revision"]
        .as_str()
        .unwrap()
        .to_owned();
    let needs_input = app
        .clone()
        .oneshot(
            Request::post("/api/processing/resume")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({"jobId": job_id, "revision": unknown_revision}).to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(needs_input.status(), StatusCode::ACCEPTED);
    assert_eq!(json_body(needs_input).await["status"], "needs_input");
    let context = app
        .clone()
        .oneshot(
            Request::get(format!("/api/processing/context?jobId={job_id}"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let revision = json_body(context).await["job"]["revision"]
        .as_str()
        .unwrap()
        .to_owned();
    let source = app
        .clone()
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "type": "file_source_instance", "name": "Primary bank",
                        "provider_id": "bank-a", "subject_id": "member-a"
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let source_id = json_body(source).await["uuid"].as_str().unwrap().to_owned();

    // Reproduce the legacy live condition: a failed duplicate already owns the
    // resolved source-context idempotency key before the canonical replay.
    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let duplicate = queue
        .adopt_bytes_in_context(
            "incoming_files",
            &format!("incoming_files:source-instance:{source_id}"),
            "pdf_import:documents",
            "statement.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            &contents,
            2_000,
        )
        .unwrap();
    let claimed = queue
        .claim_next("legacy-worker", 2_001, 500)
        .unwrap()
        .unwrap();
    assert_eq!(claimed.id, duplicate.id);
    queue
        .fail(
            &duplicate.id,
            "legacy-worker",
            "legacy duplicate",
            false,
            2_002,
        )
        .unwrap();

    let resumed = app
        .clone()
        .oneshot(
            Request::post("/api/processing/resume")
                .header("content-type", "application/json")
                .body(Body::from(
                    json!({
                        "jobId": job_id, "revision": revision,
                        "sourceInstanceId": source_id
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let resumed_status = resumed.status();
    let resumed_body = json_body(resumed).await;
    assert_eq!(resumed_status, StatusCode::OK, "{resumed_body}");
    assert_eq!(resumed_body["status"], "completed");
    let completed_job = queue.get(&job_id).unwrap().unwrap();
    let resolution_input = queue
        .get_artifact(&job_id, "resolution_input", "v1")
        .unwrap();
    let publication_result = queue
        .get_artifact(&job_id, "publication_result", "v1")
        .unwrap();
    let canonical = queue
        .find_completed_for_source_instance(
            "incoming_files",
            "pdf_import:documents",
            &contents,
            &source_id,
        )
        .unwrap();
    assert!(
        canonical.is_some(),
        "completed resolved job must be discoverable: state={:?}, stage={:?}, hash_matches={}, resolution={}, publication={}",
        completed_job.state,
        completed_job.domain_stage,
        completed_job.sha256 == duplicate.sha256,
        resolution_input.is_some(),
        publication_result.is_some()
    );

    let replay = app
        .oneshot(upload("equivalent", Some(&source_id)))
        .await
        .unwrap();
    let replay_status = replay.status();
    let replay_body = json_body(replay).await;
    assert_eq!(replay_status, StatusCode::OK, "{replay_body}");
    assert_eq!(replay_body["validatedRows"], 1);

    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let raw_count: i64 = database
        .query_row("select count(*) from pdf_imports", [], |row| row.get(0))
        .unwrap();
    let published_count: i64 = database
        .query_row("select count(*) from published_transactions", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(raw_count, 1);
    assert_eq!(published_count, 1);
    let processing = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    let job_count: i64 = processing
        .query_row("select count(*) from processing_jobs", [], |row| row.get(0))
        .unwrap();
    assert_eq!(job_count, 2, "replay must not create a third job");
}

#[test]
fn a_new_process_resumes_form_publication_from_the_durable_envelope() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "incoming_files",
            "pdf_import:documents",
            "statement.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            &workbook_bytes(),
            1_000,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "submission_envelope",
            "v1",
            &json!({
                "version": 1,
                "type": "pdf_import",
                "fileField": "documents",
                "fields": {"type": "pdf_import"},
                "source": {
                    "fileName": "statement.xlsx",
                    "storedAs": "uploads/recovered.xlsx",
                    "mediaType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                }
            }),
            1_001,
        )
        .unwrap();
    drop(queue);

    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let runtime =
        FormRuntime::from_registry(root.path(), extracted_pdf_registry(root.path())).unwrap();
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1,
        "formats": [{
            "id": "spreadsheet-statement", "version": "1.0.0",
            "tables": [{
                "role": "transactions", "min": 1, "max": 2,
                "schema": {"type": "object"}
            }]
        }]
    }))
    .unwrap();

    let run = run_form_worker_once(
        &runtime,
        &queue,
        &known_spreadsheet_formats(),
        &semantics,
        None,
        "recovery-worker",
        2_000,
        500,
        20 * 1024 * 1024,
    )
    .unwrap();

    assert_eq!(run, WorkerRun::Completed(job.id.clone()));
    let resumed = queue.get(&job.id).unwrap().unwrap();
    assert_eq!(resumed.domain_stage, DomainStage::Completed);
    assert_eq!(resumed.state, JobState::Completed);
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let documents: String = database
        .query_row("select documents from pdf_imports", [], |row| row.get(0))
        .unwrap();
    let documents: Value = serde_json::from_str(&documents).unwrap();
    assert_eq!(documents[0]["description"], "Coffee");
}

#[test]
fn mapping_needs_confirmation_stops_resumed_form_before_raw_or_stable_publication() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "incoming_files",
            "pdf_import:documents",
            "statement.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            &workbook_bytes(),
            1_000,
        )
        .unwrap();
    queue.put_artifact(&job.id, "submission_envelope", "v1", &json!({
        "version": 1, "type": "pdf_import", "fileField": "documents",
        "fields": {"type": "pdf_import"}, "source": {"mediaType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    }), 1_001).unwrap();
    let runtime =
        FormRuntime::from_registry(root.path(), extracted_pdf_registry(root.path())).unwrap();
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1, "formats": [{"id": "spreadsheet-statement", "version": "1.0.0", "tables": [{
            "role": "transactions", "min": 1, "max": 2, "schema": {"type": "object"}
        }]}]
    }))
    .unwrap();
    let mappings = datapath_data_contracts::ContractMappingRegistry::from_value(json!({
        "version": 1, "mappings": [{
            "resourceId": "incoming_files", "id": "spreadsheet_transactions", "version": "1",
            "status": "needs_confirmation",
            "sourceFormat": {"id": "spreadsheet-statement", "version": "1.0.0"},
            "targetContract": {"id": "transactions", "version": "v1"},
            "view": "spreadsheet_transactions_v1", "confidence": 0.8,
            "fields": [{"target": "value", "sources": ["amount"], "expression": "amount", "conversion": "signed"}],
            "assumptions": [], "diagnostics": [{"code": "SUBJECT_REQUIRED", "message": "Choose owner"}]
        }]
    })).unwrap();
    let contracts = datapath_data_contracts::StableContractRegistry::from_value(json!({
        "version": 1, "contracts": [{"id": "transactions", "version": "v1", "schema": {"type": "object"}}]
    })).unwrap();
    let assertion_root = TempDir::new().unwrap();
    let assertion_path = assertion_root.path().join("assertions.json");
    fs::write(
        &assertion_path,
        json!({"version": 1, "sets": []}).to_string(),
    )
    .unwrap();
    let registries = ContractPipelineRegistries::new(
        mappings,
        contracts,
        load_contract_assertion_registry(&assertion_path).unwrap(),
    );

    let resumed = resume_form_job_with_contracts(
        &runtime,
        &queue,
        &known_spreadsheet_formats(),
        &semantics,
        Some(&registries),
        &job.id,
        20 * 1024 * 1024,
        2_000,
    )
    .unwrap();

    assert_eq!(resumed.domain_stage, DomainStage::NeedsInput);
    assert!(queue
        .get_artifact(&job.id, "mapping_resolution", "v1")
        .unwrap()
        .is_some());
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap(),
        None
    );
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let raw_count: i64 = database
        .query_row("select count(*) from pdf_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(raw_count, 0);
}

#[tokio::test]
async fn active_mapping_validates_and_publishes_transactions_atomically() {
    verify_tabular_publication(
        "statement.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        &workbook_bytes(),
        "Transactions",
    )
    .await;
}

#[tokio::test]
async fn csv_and_tsv_publish_through_http_and_worker_without_replay_duplicates() {
    verify_tabular_publication(
        "statement.csv",
        "text/csv",
        b"Date,Description,Amount\n2026-10-20,Coffee,-4.5\n",
        "table_0",
    )
    .await;
    verify_tabular_publication(
        "statement.tsv",
        "text/tab-separated-values",
        b"Date\tDescription\tAmount\n2026-10-20\tCoffee\t-4.5\n",
        "table_0",
    )
    .await;
}

const SPREADSHEET_TRANSACTIONS_SQL: &str = "SELECT 'transactions/v1' AS contract, imports.uuid AS id, json_object('source_file_sha256', json_extract(rows.value, '$._datapath.sourceFileSha256'), 'source_format_id', 'spreadsheet-statement', 'source_format_version', '1.0.0', 'source_table_id', json_extract(rows.value, '$._datapath.sourceTableId'), 'source_row_index', json_extract(rows.value, '$._datapath.physicalRowIndex')) AS provenance, imports.subject_id AS subject_id, imports.provider_id AS provider_id, '2026-10-30T04:46:00Z' AS occurred_at, CAST(json_extract(rows.value, '$.amount') AS REAL) AS value, 'EUR' AS currency, 'synthetic-key-1' AS unique_key, json_extract(rows.value, '$.description') AS description FROM pdf_imports AS imports JOIN json_each(imports.documents) AS rows";

fn provision_spreadsheet_views(root: &std::path::Path) {
    let db = common::provision_database(root, "incoming_files", "incoming-files.sqlite", "");
    common::create_view(
        &db,
        "spreadsheet_transactions_v1",
        SPREADSHEET_TRANSACTIONS_SQL,
    );
    common::create_view(
        &db,
        "tags_current",
        "SELECT NULL AS tag_id, NULL AS name WHERE 0",
    );
    common::create_view(
        &db, "transaction_tag_assignments",
        "SELECT provider_id, subject_id, unique_key, 'unmatched' AS merchant_status, NULL AS merchant_tag_id, '[]' AS merchant_matches, '[]' AS rule_matches, '[]' AS group_tag_ids FROM transactions_stable",
    );
    for model in [
        "transactions_stable",
        "transaction_file_labels",
        "transactions_tagged",
    ] {
        common::create_view(&db, model, &common::banking_model(model));
    }
}

async fn verify_tabular_publication(name: &str, media_type: &str, contents: &[u8], table_id: &str) {
    let root = TempDir::new().unwrap();
    let registry = extracted_pdf_registry(root.path());
    provision_spreadsheet_views(root.path());
    let queue = FileQueue::new(root.path().join("processing")).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "incoming_files",
            "pdf_import:documents",
            name,
            media_type,
            contents,
            1_000,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "submission_envelope",
            "v1",
            &json!({
                "version": 1, "type": "pdf_import", "fileField": "documents",
                "fields": {
                    "type": "pdf_import",
                    "source_instance_id": "d8b5a75f-8ce3-4c9d-8944-bcae2933ff21",
                    "provider_id": "bank-a",
                    "subject_id": "roman"
                },
                "source": {"mediaType": media_type}
            }),
            1_001,
        )
        .unwrap();
    let runtime = FormRuntime::from_registry(root.path(), registry.clone()).unwrap();
    let semantics = || {
        datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1, "formats": [{"id": "spreadsheet-statement", "version": "1.0.0", "tables": [{
            "role": "transactions", "min": 1, "max": 2, "schema": {"type": "object"}
        }]}]
    }))
    .unwrap()
    };
    let mappings = |version: &str| {
        datapath_data_contracts::ContractMappingRegistry::from_value(json!({
        "version": 1, "mappings": [{
            "resourceId": "incoming_files", "id": "spreadsheet_transactions", "version": version,
            "status": "needs_confirmation", "sourceFormat": {"id": "spreadsheet-statement", "version": "1.0.0"},
            "targetContract": {"id": "transactions", "version": "v1"},
            "view": "spreadsheet_transactions_v1", "confidence": 1.0,
            "fields": [{"target": "value", "sources": ["amount"], "expression": "amount", "conversion": "signed"}],
            "assumptions": [], "diagnostics": [
                {"code": "SUBJECT_REQUIRED", "message": "Choose owner"},
                {"code": "PROVIDER_REQUIRED", "message": "Choose provider"}
            ]
        }]
    })).unwrap()
    };
    let contracts = || {
        datapath_data_contracts::StableContractRegistry::from_value(json!({
        "version": 1, "contracts": [{"id": "transactions", "version": "v1", "schema": serde_json::from_str::<Value>(datapath_data_contracts::TRANSACTION_V1_SCHEMA).unwrap()}]
    })).unwrap()
    };
    let assertion_root = TempDir::new().unwrap();
    let assertion_path = assertion_root.path().join("assertions.json");
    fs::write(&assertion_path, json!({"version": 1, "sets": [{
        "resourceId": "incoming_files", "id": "spreadsheet_transactions_v1", "declaration": {
            "version": 1, "dialect": "sqlite", "view": "spreadsheet_transactions_v1", "assertions": [
                {"id": "key_present", "type": "non_null", "column": "unique_key"},
                {"id": "key_unique", "type": "unique", "columns": ["unique_key"], "scope": ["provider_id", "subject_id"]}
            ]
        }
    }]}).to_string()).unwrap();
    let semantics_registry = semantics();
    let registries = ContractPipelineRegistries::new(
        mappings("1"),
        contracts(),
        load_contract_assertion_registry(&assertion_path).unwrap(),
    )
    .with_storage(root.path(), &registry)
    .unwrap();

    let run_worker = |now| {
        run_form_worker_once(
            &runtime,
            &queue,
            &known_spreadsheet_formats(),
            &semantics_registry,
            Some(&registries),
            "contract-worker",
            now,
            500,
            20 * 1024 * 1024,
        )
        .unwrap()
    };
    assert_eq!(run_worker(2_000), WorkerRun::Completed(job.id.clone()));
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap()
            .unwrap()["validatedRows"],
        1
    );
    let database =
        Connection::open(root.path().join("incoming_files/incoming-files.sqlite")).unwrap();
    let published: i64 = database
        .query_row("select count(*) from published_transactions", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(published, 1);
    let payload: String = database
        .query_row(
            "select payload_json from published_transactions",
            [],
            |row| row.get(0),
        )
        .unwrap();
    let http_root = TempDir::new().unwrap();
    extracted_pdf_registry(http_root.path());
    provision_spreadsheet_views(http_root.path());
    let http_runtime = FormRuntime::from_registry(http_root.path(), registry.clone()).unwrap();
    let source = http_runtime
        .submit(json!({
            "type": "file_source_instance", "name": "Statement",
            "provider_id": "bank-a", "subject_id": "roman"
        }))
        .unwrap();
    let http_contracts = ContractPipelineRegistries::new(
        mappings("1"),
        contracts(),
        load_contract_assertion_registry(&assertion_path).unwrap(),
    )
    .with_storage(http_root.path(), &registry)
    .unwrap();
    let app = build_router_with_contract_pipeline(
        registry.clone(),
        http_root.path(),
        known_spreadsheet_formats(),
        semantics(),
        http_contracts,
    )
    .unwrap();
    let upload = || {
        Request::post("/api/forms")
            .header(
                "content-type",
                "multipart/form-data; boundary=worker-parity",
            )
            .body(Body::from(multipart_body_for_type_with_fields(
                "worker-parity",
                "pdf_import",
                &[("source_instance_id", source["uuid"].as_str().unwrap())],
                "documents",
                name,
                media_type,
                &queue.read_job_bytes(&job).unwrap(),
            )))
            .unwrap()
    };
    let response = app.clone().oneshot(upload()).await.unwrap();
    assert_eq!(
        response.status(),
        StatusCode::OK,
        "{:?}",
        json_body(response).await
    );
    let stable_rows = |db: &Connection| {
        db.query_row(
        "SELECT json_group_array(json_array(unique_key, provider_id, subject_id, occurred_at, value, currency, description, json(provenance))) FROM transactions_stable",
        [], |row| row.get::<_, String>(0),
    ).unwrap()
    };
    let http_db = Connection::open(
        http_root
            .path()
            .join("incoming_files/incoming-files.sqlite"),
    )
    .unwrap();
    assert_eq!(stable_rows(&database), stable_rows(&http_db));
    let before_replay = stable_rows(&http_db);
    let get_uploads = |uri: String| {
        app.clone()
            .oneshot(Request::get(uri).body(Body::empty()).unwrap())
    };
    let queue_url = "/api/processing/uploads?resourceId=incoming_files";
    let uploads = json_body(get_uploads(queue_url.to_owned()).await.unwrap()).await;
    assert_eq!(uploads["items"][0]["name"], name);
    assert_eq!(uploads["items"][0]["stage"], "completed");
    assert!(uploads["items"][0]["relativePath"].is_null());
    let id = uploads["items"][0]["jobId"].as_str().unwrap();
    let preview = json_body(
        get_uploads(format!("{queue_url}&jobId={id}"))
            .await
            .unwrap(),
    )
    .await;
    assert_eq!(preview["tables"][0]["columns"][1], "Description");
    assert_eq!(preview["tables"][0]["rows"][0][1], "Coffee");
    assert!(preview["tables"][0]["locations"][0][1]
        .as_str()
        .unwrap()
        .contains("column"));
    let wrong_resource = get_uploads(format!(
        "/api/processing/uploads?resourceId=other&jobId={id}"
    ))
    .await
    .unwrap();
    assert_eq!(wrong_resource.status(), StatusCode::NOT_FOUND);
    let replay = app.oneshot(upload()).await.unwrap();
    assert_eq!(replay.status(), StatusCode::OK);
    assert_eq!(stable_rows(&http_db), before_replay);
    let raw_count: i64 = http_db
        .query_row("SELECT count(*) FROM pdf_imports", [], |r| r.get(0))
        .unwrap();
    assert_eq!(raw_count, 1);
    // Recreate the durable state after SQLite committed but before the queue
    // recorded the receipt. The original worker's lease expires before retry.
    let processing = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    processing
        .execute(
            "DELETE FROM processing_artifacts WHERE job_id = ?1 AND kind = 'publication_result'",
            [&job.id],
        )
        .unwrap();
    processing
        .execute(
            "UPDATE processing_jobs SET state='running', domain_stage='validating',
         lease_owner='lost-worker', lease_expires_at=2100 WHERE id=?1",
            [&job.id],
        )
        .unwrap();
    assert_eq!(run_worker(2_200), WorkerRun::Completed(job.id.clone()));
    let recovered: String = database
        .query_row(
            "SELECT payload_json FROM published_transactions",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(recovered, payload);
    for table in ["pdf_imports", "transaction_publication_inputs"] {
        let count: i64 = database
            .query_row(&format!("SELECT count(*) FROM {table}"), [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(count, 1, "{table} duplicated after recovery");
    }
    let payload: Value = serde_json::from_str(&payload).unwrap();
    assert_eq!(payload["provenance"]["source_file_sha256"], job.sha256);
    assert_eq!(payload["provenance"]["source_table_id"], table_id);
    assert_eq!(payload["provenance"]["source_row_index"], 0);
    assert_eq!(payload["provider_id"], "bank-a");
    assert_eq!(payload["subject_id"], "roman");
    assert!(payload["unique_key"].as_str().unwrap().starts_with("txfp:"));
    // A rejected raw import remains available for diagnosis but cannot leak
    // into the snapshot or poison a later valid import.
    let query = SPREADSHEET_TRANSACTIONS_SQL.replace(
        "'EUR' AS currency",
        "CASE WHEN imports.subject_id = 'invalid' THEN 'INVALID' ELSE 'EUR' END AS currency",
    );
    database
        .execute_batch(&format!(
        "DROP VIEW spreadsheet_transactions_v1; CREATE VIEW spreadsheet_transactions_v1 AS {query}"
    ))
        .unwrap();
    let extension = name.rsplit_once('.').unwrap().1;
    let overlap = format!("overlap.{extension}");
    let run = |subject: &str, now: i64| {
        let mut bytes = contents.to_vec();
        if subject == "roman" {
            bytes.push(b'\n');
        }
        let job = queue
            .adopt_bytes_in_context(
                "incoming_files",
                "incoming_files",
                &format!("{subject}-{now}"),
                if subject == "roman" { &overlap } else { name },
                media_type,
                &bytes,
                now,
            )
            .unwrap();
        queue
            .put_artifact(
                &job.id,
                "submission_envelope",
                "v1",
                &json!({
                    "version": 1, "type": "pdf_import", "fileField": "documents",
                    "fields": {
                        "type": "pdf_import",
                        "source_instance_id": "d8b5a75f-8ce3-4c9d-8944-bcae2933ff21",
                        "provider_id": "bank-a",
                        "subject_id": subject
                    },
                    "source": {"mediaType": media_type}
                }),
                now,
            )
            .unwrap();
        let result = run_worker(now);
        (job.id, result)
    };
    let (id, result) = run("roman", 2_500);
    assert_eq!(result, WorkerRun::Completed(id));
    let files: String = database
        .query_row(
            "SELECT source_files FROM transaction_file_labels",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(files, format!("{overlap}, {name}"));
    let payload: Value = serde_json::from_str(
        &database
            .query_row(
                "SELECT payload_json FROM published_transactions",
                [],
                |row| row.get::<_, String>(0),
            )
            .unwrap(),
    )
    .unwrap();
    let graphql_source_rows = || {
        database.query_row(
        "SELECT json_group_array(json_array(unique_key, provider_id, subject_id, occurred_at, value, currency, description, source_files)) FROM transactions_tagged",
        [], |row| row.get::<_, String>(0),
    ).unwrap()
    };
    let stable_before = stable_rows(&database);
    let graphql_source_before = graphql_source_rows();
    let (id, result) = run("invalid", 3_000);
    assert_eq!(result, WorkerRun::Failed(id.clone()));
    assert_eq!(
        queue.get(&id).unwrap().unwrap().domain_stage,
        DomainStage::Failed
    );
    assert!(queue
        .get_artifact(&id, "publication_result", "v1")
        .unwrap()
        .is_none());
    assert_eq!(stable_rows(&database), stable_before);
    assert_eq!(graphql_source_rows(), graphql_source_before);
    let visible: String = database
        .query_row(
            "SELECT payload_json FROM published_transactions",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(serde_json::from_str::<Value>(&visible).unwrap(), payload);
    let unchanged_files: String = database
        .query_row(
            "SELECT source_files FROM transaction_file_labels",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(unchanged_files, files);

    let (id, result) = run("other-owner", 4_000);
    assert_eq!(result, WorkerRun::Completed(id));
    let subjects: String = database.query_row(
        "SELECT group_concat(subject_id, ',') FROM (SELECT subject_id FROM transactions_stable ORDER BY subject_id)",
        [], |row| row.get(0),
    ).unwrap();
    assert_eq!(subjects, "other-owner,roman");
    let raw_count: i64 = database
        .query_row("SELECT count(*) FROM pdf_imports", [], |row| row.get(0))
        .unwrap();
    assert_eq!(raw_count, 4);
    let before = stable_rows(&database);
    let revision = "incoming_files:spreadsheet_transactions:1";
    let accepted: String = database
        .query_row(
            "SELECT uuid FROM pdf_imports WHERE subject_id='other-owner'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let invalid: String = database
        .query_row(
            "SELECT uuid FROM pdf_imports WHERE subject_id='invalid'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert!(registries
        .rebuild_transaction_history(revision, &[accepted.clone(), invalid])
        .is_err());
    assert_eq!(stable_rows(&database), before);
    for _ in 0..2 {
        registries
            .rebuild_transaction_history(revision, std::slice::from_ref(&accepted))
            .unwrap();
        assert_eq!(stable_rows(&database), before);
    }
    let new_revision = ContractPipelineRegistries::new(
        mappings("2"),
        contracts(),
        load_contract_assertion_registry(&assertion_path).unwrap(),
    )
    .with_storage(root.path(), &registry)
    .unwrap();
    let revision = "incoming_files:spreadsheet_transactions:2";
    let receipt = new_revision
        .rebuild_transaction_history(revision, &[accepted])
        .unwrap();
    assert_eq!(receipt["mappingRevision"], revision);
    assert_eq!(stable_rows(&database), before);
}

#[tokio::test]
async fn parses_binary_xls_multipart_through_the_shared_processing_core() {
    let root = TempDir::new().unwrap();
    let app = build_router(banking_registry(root.path()), root.path()).unwrap();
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

    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(
        body["tables"][0]["columns"],
        json!(["Date", "Description", "Amount", "Posted"])
    );
    assert_eq!(
        body["tables"][0]["rows"][0],
        json!(["2026-10-20", "Coffee", -4.5, "TRUE"])
    );
    let stored_as = body["tables"][0]["source"]["storedAs"].as_str().unwrap();
    assert!(stored_as.ends_with(".xls"));
    assert!(root.path().join("banking").join(stored_as).is_file());
}

#[tokio::test]
async fn multipart_errors_do_not_store_originals() {
    let root = TempDir::new().unwrap();
    let app = build_router(banking_registry(root.path()), root.path()).unwrap();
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
    fs::write(
        &path,
        serde_json::to_vec(&todo_registry(root.path())).unwrap(),
    )
    .unwrap();

    let loaded = load_registry(&path).unwrap();

    assert_eq!(loaded["todo_action"].resource_id, "todos");
}

#[test]
fn loads_the_compiled_extraction_registry_used_by_the_runtime() {
    let root = TempDir::new().unwrap();
    let path = root.path().join("extraction-formats.json");
    fs::write(&path, json!({
        "version": 1,
        "formats": [{
            "resourceId": "incoming_files",
            "id": "simple",
            "format": "version: 0\nid: simple\nformatVersion: 1.0.0\ninput: {accepts: [pdf]}\nlayout: {columns: [{id: id, index: 0}]}\nrecords: {source: physicalRows, group: {startWhen: {column: id, matches: {type: text}}, continueWhile: {column: id, empty: true}}, fields: {id: {select: {item: primary, column: id}, parse: text}}}\noutput: {mode: records, schema: {file: output.json}}\n",
            "outputSchema": {"type": "array"},
            "digest": "a".repeat(64)
        }]
    }).to_string()).unwrap();

    let loaded = load_extraction_registry(&path).unwrap();
    assert_eq!(
        loaded
            .resolve(
                &serde_json::from_value(json!({
                    "version": 0,
                    "source": {"kind": "pdf", "sha256": "fixture"},
                    "pages": [], "observations": [], "tables": []
                }))
                .unwrap()
            )
            .status,
        datapath_extract::RegistryStatus::UnknownFormat
    );
}

#[test]
fn loads_the_compiled_semantic_registry_used_by_the_runtime() {
    let root = TempDir::new().unwrap();
    let path = root.path().join("source-formats.json");
    fs::write(
        &path,
        json!({
            "version": 1,
            "formats": [{
                "id": "bank-a", "version": "1",
                "tables": [{
                    "role": "transactions", "min": 1, "max": 1,
                    "schema": {"type": "object"}
                }]
            }]
        })
        .to_string(),
    )
    .unwrap();

    let loaded = load_semantic_registry(&path).unwrap();
    assert_eq!(
        loaded.resolve(&serde_json::from_value(json!({
            "version": "extracted-dataset/v1",
            "source": {"sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "original_name": "x.xls", "media_type": "application/vnd.ms-excel", "byte_size": 1},
            "extractor": {"id": "test", "version": "1", "providers": []},
            "status": "accepted",
            "tables": [{"id": "t1", "name": "Transactions", "columns": [], "rows": []}],
            "quality": {"score": 1.0}, "diagnostics": []
        })).unwrap()).status,
        datapath_data_contracts::SemanticStatus::Matched
    );
}

#[test]
fn loads_compiled_contract_pipeline_registries_used_by_form_api() {
    let root = TempDir::new().unwrap();
    let mappings_path = root.path().join("contract-mappings.json");
    let contracts_path = root.path().join("stable-contracts.json");
    let assertions_path = root.path().join("contract-assertions.json");
    fs::write(&mappings_path, json!({
        "version": 1,
        "mappings": [{
            "resourceId": "banking", "id": "bank_a_transactions", "version": "1",
            "status": "needs_confirmation",
            "sourceFormat": {"id": "bank_a", "version": "1"},
            "targetContract": {"id": "transactions", "version": "v1"},
            "view": "bank_a_transactions_v1", "confidence": 0.8,
            "fields": [{"target": "value", "sources": ["amount"], "expression": "amount", "conversion": "signed"}],
            "assumptions": [], "diagnostics": [{"code": "SUBJECT_REQUIRED", "message": "Choose owner"}]
        }]
    }).to_string()).unwrap();
    fs::write(
        &contracts_path,
        json!({
            "version": 1,
            "contracts": [{"id": "transactions", "version": "v1", "schema": {"type": "object"}}]
        })
        .to_string(),
    )
    .unwrap();
    fs::write(&assertions_path, json!({
        "version": 1,
        "sets": [{"resourceId": "banking", "id": "bank_a_transactions_v1", "declaration": {
            "version": 1, "dialect": "sqlite", "view": "bank_a_transactions_v1", "assertions": []
        }}]
    }).to_string()).unwrap();

    let mappings = load_contract_mapping_registry(&mappings_path).unwrap();
    assert_eq!(
        mappings.resolve_source("bank_a", "1").status,
        datapath_data_contracts::ContractMappingStatus::NeedsConfirmation
    );
    load_stable_contract_registry(&contracts_path).unwrap();
    let assertions = load_contract_assertion_registry(&assertions_path).unwrap();
    assert!(assertions
        .get("banking", "bank_a_transactions_v1")
        .is_some());
}

#[tokio::test]
async fn known_pdf_records_reach_semantic_matching() {
    let root = TempDir::new().unwrap();
    let semantics = datapath_data_contracts::SemanticRegistry::from_value(json!({
        "version": 1, "formats": [{
            "id": "semantic-pdf", "version": "1.0.0", "tables": [{
                "role": "document", "min": 1, "max": 1, "schema": {
                    "type": "object", "required": ["name", "columns", "rows"],
                    "properties": {
                        "name": {"const": "simple-pdf"},
                        "columns": {"const": ["id"]},
                        "rows": {"const": [["7"]]}
                    }
                }
            }]
        }]
    }))
    .unwrap();
    let app = datapath_form_api::build_router_with_processing_registries(
        extracted_pdf_registry(root.path()),
        root.path(),
        known_pdf_formats(),
        semantics,
    )
    .unwrap();
    let bytes = native_pdf_with_content(
        "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj 150 0 Td (Title) Tj 1 0 0 1 50 700 Tm (7) Tj ET",
    );
    let response = app
        .oneshot(
            Request::post("/api/forms")
                .header("content-type", "multipart/form-data; boundary=semantic-pdf")
                .body(Body::from(multipart_body_for_type(
                    "semantic-pdf",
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
    assert_eq!(response.status(), StatusCode::OK);
    let db = Connection::open(root.path().join("processing/processing.sqlite")).unwrap();
    let stage: String = db
        .query_row("SELECT domain_stage FROM processing_jobs", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(stage, "completed");
    let resolution: String = db
        .query_row(
            "SELECT payload_json FROM processing_artifacts WHERE kind = 'semantic_resolution'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(&resolution).unwrap()["selected"]["id"],
        "semantic-pdf"
    );
}

fn banking_tag_registry(types: &[&str]) -> DataTypeRegistry {
    let resource = banking_resource();
    let manifest: Value =
        serde_json::from_slice(&fs::read(resource.join("index.json")).unwrap()).unwrap();
    let declarations = manifest["dataTypes"].as_array().unwrap();
    let mut registry = HashMap::new();
    for &name in types {
        let declaration = declarations
            .iter()
            .find(|declaration| declaration["type"] == name)
            .unwrap();
        let type_name = name.to_owned();
        let schema_path = resource.join(declaration["schema"].as_str().unwrap());
        registry.insert(
            type_name.clone(),
            RegistryDataType {
                type_name,
                table: declaration["table"].as_str().unwrap().to_owned(),
                resource_id: "banking".into(),
                storage: RegistryStorage {
                    driver: "sqlite".into(),
                    path: "banking.sqlite".into(),
                },
                source_instance: None,
                write_check: declaration["writeCheck"].as_str().map(str::to_owned),
                schema: serde_json::from_slice(&fs::read(schema_path).unwrap()).unwrap(),
            },
        );
    }
    registry
}

#[tokio::test]
async fn banking_tag_batch_creates_rule_and_rejects_a_cycle_atomically() {
    let root = TempDir::new().unwrap();
    let registry = banking_tag_registry(&[
        "bank_tag_event",
        "bank_tag_rule_event",
        "bank_tag_link_event",
    ]);
    let db = common::provision_database(root.path(), "banking", "banking.sqlite", "");
    for table in ["tag_events", "tag_rule_events", "tag_link_events"] {
        let columns = common::banking_model(table);
        db.execute_batch(&format!("CREATE TABLE {table} ({columns})"))
            .unwrap();
    }
    for model in [
        "tags_current",
        "tag_rules_current",
        "tag_links_current",
        "tag_write_violations",
    ] {
        common::create_view(&db, model, &common::banking_model(model));
    }
    let app = build_router(registry, root.path()).unwrap();
    let submit = |body: Value| {
        app.clone().oneshot(
            Request::post("/api/forms")
                .header("content-type", "application/json")
                .body(Body::from(body.to_string()))
                .unwrap(),
        )
    };
    let id = |n: u8| format!("00000000-0000-4000-8000-{n:012}");
    let attribute = |n, field, value| json!({"type":"bank_tag_event","tag_id":id(n),"field":field,"value":value});
    let link = |n, child, parent| json!({"type":"bank_tag_link_event","link_id":id(n),"child_tag_id":id(child),"parent_tag_id":id(parent),"deleted":"0"});
    let response = submit(json!([
        attribute(1, "name", "Fuel"), attribute(1, "tag_kind", "group"),
        attribute(2, "name", "Travel"), attribute(2, "tag_kind", "group"),
        json!({"type":"bank_tag_rule_event","rule_id":id(3),"pattern":"OMV%","tag_id":id(1),"provider_id":"","deleted":"0"}),
        link(4, 1, 2),
    ])).await.unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let response = submit(json!([
        attribute(2, "name", "Should roll back"),
        link(5, 2, 1)
    ]))
    .await
    .unwrap();
    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    let error = json_body(response).await;
    assert!(error.to_string().contains("cycle"), "{error}");
    let db = rusqlite::Connection::open(root.path().join("banking/banking.sqlite")).unwrap();
    let name: String = db
        .query_row(
            "SELECT name FROM tags_current WHERE tag_id = ?1",
            [id(2)],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(name, "Travel");
    let links: i64 = db
        .query_row("SELECT count(*) FROM tag_link_events", [], |row| row.get(0))
        .unwrap();
    assert_eq!(links, 1);
}
