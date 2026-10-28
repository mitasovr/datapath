use std::collections::HashMap;
use std::fs;
use std::io::{Cursor, Error as IoError};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use axum::body::{to_bytes, Bytes};
use axum::extract::{Request, State};
use axum::http::{header, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use calamine::{open_workbook_from_rs, Data, Reader, Xlsx};
use datapath_form_core::{DataTypeDefinition, FormError, FormRuntime, StorageViewDefinition};
use futures_util::stream;
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use thiserror::Error;
use uuid::Uuid;

const MAX_JSON_BYTES: usize = 1024 * 1024;
const MAX_MULTIPART_BYTES: usize = 201 * 1024 * 1024;
const MAX_FILE_BYTES: usize = 20 * 1024 * 1024;
const MAX_FILES: usize = 10;

pub type DataTypeRegistry = HashMap<String, RegistryDataType>;

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RegistryDataType {
    #[serde(rename = "type")]
    pub type_name: String,
    pub table: String,
    pub resource_id: String,
    pub storage: RegistryStorage,
    pub schema: Value,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct RegistryStorage {
    pub driver: String,
    pub path: String,
    #[serde(default)]
    pub views: Vec<RegistryView>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct RegistryView {
    pub name: String,
    pub query: String,
}

#[derive(Debug, Error)]
pub enum BuildError {
    #[error("registry key {key} does not match type {type_name}")]
    RegistryKeyMismatch { key: String, type_name: String },
    #[error("unsupported storage driver: {0}")]
    UnsupportedDriver(String),
    #[error(transparent)]
    Runtime(#[from] FormError),
}

#[derive(Debug, Error)]
pub enum RegistryLoadError {
    #[error("failed to read registry: {0}")]
    Read(#[from] std::io::Error),
    #[error("failed to parse registry: {0}")]
    Parse(#[from] serde_json::Error),
}

#[derive(Clone)]
struct ApiState {
    runtime: Arc<FormRuntime>,
    storage_root: PathBuf,
    resources: Arc<HashMap<String, String>>,
}

#[derive(Debug)]
struct HttpError {
    status: StatusCode,
    code: &'static str,
    message: String,
    index: Option<usize>,
}

impl HttpError {
    fn new(status: StatusCode, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            status,
            code,
            message: message.into(),
            index: None,
        }
    }
}

impl IntoResponse for HttpError {
    fn into_response(self) -> Response {
        let mut body = Map::from_iter([
            ("code".into(), Value::String(self.code.into())),
            ("error".into(), Value::String(self.message)),
        ]);
        if let Some(index) = self.index {
            body.insert("index".into(), Value::from(index));
        }
        (self.status, Json(Value::Object(body))).into_response()
    }
}

pub fn build_router(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
) -> Result<Router, BuildError> {
    let mut definitions = Vec::with_capacity(registry.len());
    let mut views = Vec::new();
    let mut resources = HashMap::new();
    for (key, entry) in registry {
        if key != entry.type_name {
            return Err(BuildError::RegistryKeyMismatch {
                key,
                type_name: entry.type_name,
            });
        }
        if entry.storage.driver != "sqlite" {
            return Err(BuildError::UnsupportedDriver(entry.storage.driver));
        }
        resources.insert(entry.type_name.clone(), entry.resource_id.clone());
        views.extend(
            entry
                .storage
                .views
                .iter()
                .map(|view| StorageViewDefinition {
                    resource_id: entry.resource_id.clone(),
                    storage_path: entry.storage.path.clone(),
                    name: view.name.clone(),
                    query: view.query.clone(),
                }),
        );
        definitions.push(DataTypeDefinition {
            type_name: entry.type_name,
            table: entry.table,
            resource_id: entry.resource_id,
            storage_path: entry.storage.path,
            schema: entry.schema,
        });
    }
    let runtime = FormRuntime::new_with_views(storage_root.as_ref(), definitions, views)?;
    let state = ApiState {
        runtime: Arc::new(runtime),
        storage_root: storage_root.as_ref().to_path_buf(),
        resources: Arc::new(resources),
    };
    Ok(Router::new()
        .route("/healthz", get(health))
        .route("/api/forms", post(forms))
        .with_state(state))
}

pub fn load_registry(path: impl AsRef<Path>) -> Result<DataTypeRegistry, RegistryLoadError> {
    Ok(serde_json::from_slice(&fs::read(path)?)?)
}

async fn health() -> Json<Value> {
    Json(json!({"status": "ok"}))
}

async fn forms(State(state): State<ApiState>, request: Request) -> Result<Json<Value>, HttpError> {
    let content_type = request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("")
        .to_owned();
    if content_type.starts_with("application/json") {
        let bytes = to_bytes(request.into_body(), MAX_JSON_BYTES)
            .await
            .map_err(|_| {
                HttpError::new(
                    StatusCode::BAD_REQUEST,
                    "body_too_large",
                    "Request body exceeds 1 MiB",
                )
            })?;
        let payload = serde_json::from_slice(&bytes).map_err(|error| {
            HttpError::new(StatusCode::BAD_REQUEST, "malformed_body", error.to_string())
        })?;
        return state.runtime.submit(payload).map(Json).map_err(core_error);
    }
    if content_type.starts_with("multipart/form-data") {
        let bytes = to_bytes(request.into_body(), MAX_MULTIPART_BYTES)
            .await
            .map_err(|_| {
                HttpError::new(
                    StatusCode::BAD_REQUEST,
                    "body_too_large",
                    "Multipart body is too large",
                )
            })?;
        return handle_multipart(&state, &content_type, bytes)
            .await
            .map(Json);
    }
    Err(HttpError::new(
        StatusCode::UNSUPPORTED_MEDIA_TYPE,
        "unsupported_content_type",
        "Content-Type must be application/json or multipart/form-data",
    ))
}

fn core_error(error: FormError) -> HttpError {
    let status = match error.code() {
        "invalid_entity" | "unknown_type" | "incompatible_storage" => {
            StatusCode::UNPROCESSABLE_ENTITY
        }
        "invalid_resource" | "storage_unavailable" => StatusCode::INTERNAL_SERVER_ERROR,
        _ => StatusCode::INTERNAL_SERVER_ERROR,
    };
    HttpError {
        status,
        code: error.code(),
        message: error.to_string(),
        index: error.index(),
    }
}

struct Upload {
    field_name: String,
    file_name: String,
    media_type: String,
    contents: Bytes,
}

async fn handle_multipart(
    state: &ApiState,
    content_type: &str,
    bytes: Bytes,
) -> Result<Value, HttpError> {
    let boundary = multer::parse_boundary(content_type).map_err(multipart_error)?;
    let input = stream::once(async move { Ok::<Bytes, IoError>(bytes) });
    let mut multipart = multer::Multipart::new(input, boundary);
    let mut fields = Map::new();
    let mut uploads = Vec::new();
    while let Some(field) = multipart.next_field().await.map_err(multipart_error)? {
        let name = field.name().unwrap_or_default().to_owned();
        if let Some(file_name) = field.file_name().map(str::to_owned) {
            if uploads.len() >= MAX_FILES {
                return Err(HttpError::new(
                    StatusCode::BAD_REQUEST,
                    "malformed_body",
                    "A form may contain at most 10 files",
                ));
            }
            let media_type = field
                .content_type()
                .map(ToString::to_string)
                .unwrap_or_else(|| "application/octet-stream".into());
            let contents = field.bytes().await.map_err(multipart_error)?;
            if contents.len() > MAX_FILE_BYTES {
                return Err(HttpError::new(
                    StatusCode::BAD_REQUEST,
                    "body_too_large",
                    format!("File exceeds 20 MiB: {file_name}"),
                ));
            }
            uploads.push(Upload {
                field_name: name,
                file_name,
                media_type,
                contents,
            });
        } else {
            let value = field.text().await.map_err(multipart_error)?;
            fields.insert(name, Value::String(value));
        }
    }
    let type_name = fields.get("type").and_then(Value::as_str).ok_or_else(|| {
        HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_entity",
            "Form entity requires a string type",
        )
    })?;
    let resource_id = state.resources.get(type_name).cloned().ok_or_else(|| {
        HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "unknown_type",
            format!("Unknown form type: {type_name}"),
        )
    })?;

    let mut prepared_files = Vec::new();
    let mut tables_by_field = HashMap::<String, Vec<Value>>::new();
    for upload in uploads {
        if !upload.file_name.to_ascii_lowercase().ends_with(".xlsx") {
            return Err(HttpError::new(
                StatusCode::BAD_REQUEST,
                "unsupported_input",
                format!("No parser is available for file: {}", upload.file_name),
            ));
        }
        let stored_name = format!("{}.xlsx", Uuid::new_v4());
        let stored_as = format!("uploads/{stored_name}");
        let source = json!({
            "fileName": upload.file_name,
            "storedAs": stored_as,
            "mediaType": upload.media_type,
        });
        let parsed = parse_xlsx(&upload.contents)?;
        tables_by_field
            .entry(upload.field_name)
            .or_default()
            .extend(parsed.into_iter().map(|mut table| {
                table
                    .as_object_mut()
                    .expect("table is an object")
                    .insert("source".into(), source.clone());
                table
            }));
        prepared_files.push((stored_name, upload.contents));
    }
    for (field_name, tables) in tables_by_field {
        fields.insert(field_name, Value::Array(tables));
    }

    let result = state
        .runtime
        .submit(Value::Object(fields))
        .map_err(core_error)?;
    if !prepared_files.is_empty() {
        let upload_root = state.storage_root.join(resource_id).join("uploads");
        fs::create_dir_all(&upload_root).map_err(storage_http_error)?;
        let mut stored = Vec::new();
        for (name, contents) in prepared_files {
            let path = upload_root.join(name);
            if let Err(error) = fs::write(&path, contents) {
                for path in stored {
                    let _ = fs::remove_file(path);
                }
                return Err(storage_http_error(error));
            }
            stored.push(path);
        }
    }
    Ok(result)
}

fn parse_xlsx(contents: &[u8]) -> Result<Vec<Value>, HttpError> {
    let cursor = Cursor::new(contents.to_vec());
    let mut workbook: Xlsx<_> = open_workbook_from_rs(cursor).map_err(|error| {
        HttpError::new(
            StatusCode::BAD_REQUEST,
            "unsupported_input",
            format!("Invalid XLSX file: {error}"),
        )
    })?;
    let mut tables = Vec::new();
    for name in workbook.sheet_names() {
        let range = workbook.worksheet_range(&name).map_err(|error| {
            HttpError::new(
                StatusCode::BAD_REQUEST,
                "unsupported_input",
                format!("Invalid XLSX worksheet: {error}"),
            )
        })?;
        let mut rows = range
            .rows()
            .map(|row| row.iter().map(cell_value).collect::<Vec<_>>())
            .collect::<Vec<_>>();
        while rows.first().is_some_and(|row| row.iter().all(is_empty)) {
            rows.remove(0);
        }
        while !rows.is_empty() && rows.iter().all(|row| row.first().is_none_or(is_empty)) {
            for row in &mut rows {
                if !row.is_empty() {
                    row.remove(0);
                }
            }
        }
        if rows.is_empty() || rows[0].iter().all(is_empty) {
            continue;
        }
        let header = rows.remove(0);
        let width = std::iter::once(header.len())
            .chain(rows.iter().map(Vec::len))
            .max()
            .unwrap_or(0);
        let columns = (0..width)
            .map(|index| {
                header
                    .get(index)
                    .filter(|value| !is_empty(value))
                    .map(value_label)
                    .unwrap_or_else(|| format!("Column {}", index + 1))
            })
            .collect::<Vec<_>>();
        tables.push(json!({"name": name, "columns": columns, "rows": rows}));
    }
    Ok(tables)
}

fn cell_value(cell: &Data) -> Value {
    match cell {
        Data::Empty => Value::Null,
        Data::Int(value) => Value::from(*value),
        Data::Float(value) => Value::from(*value),
        Data::String(value) => Value::String(value.clone()),
        Data::Bool(value) => Value::Bool(*value),
        Data::DateTime(value) => Value::String(value.to_string()),
        Data::DateTimeIso(value) | Data::DurationIso(value) => Value::String(value.clone()),
        Data::Error(value) => Value::String(value.to_string()),
    }
}

fn is_empty(value: &Value) -> bool {
    value.is_null() || value.as_str().is_some_and(|value| value.trim().is_empty())
}

fn value_label(value: &Value) -> String {
    value
        .as_str()
        .map(str::to_owned)
        .unwrap_or_else(|| value.to_string())
}

fn multipart_error(error: impl std::fmt::Display) -> HttpError {
    HttpError::new(StatusCode::BAD_REQUEST, "malformed_body", error.to_string())
}

fn storage_http_error(error: impl std::fmt::Display) -> HttpError {
    HttpError::new(
        StatusCode::INTERNAL_SERVER_ERROR,
        "storage_unavailable",
        error.to_string(),
    )
}
