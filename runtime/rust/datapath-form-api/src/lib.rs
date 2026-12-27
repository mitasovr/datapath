use std::collections::BTreeMap;
use std::error::Error;
use std::io::Error as IoError;
use std::path::Path;
use std::sync::Arc;

use axum::body::{to_bytes, Bytes};
use axum::extract::{Request, State};
use axum::http::{header, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
pub use datapath_form_core::{
    load_registry, DataTypeRegistry, RegistryBuildError as BuildError, RegistryDataType,
    RegistryLoadError, RegistryStorage,
};
use datapath_form_core::{FormError, FormRuntime};
use datapath_processing_core::{extract_file, FileDescriptor, ParsedFile};
use futures_util::stream;
use http_body_util::LengthLimitError;
use serde_json::{json, Map, Value};

const MAX_JSON_BYTES: usize = 1024 * 1024;
const MAX_MULTIPART_BYTES: usize = 201 * 1024 * 1024;
const MAX_FILE_BYTES: usize = 20 * 1024 * 1024;
const MAX_FILES: usize = 10;

#[derive(Debug)]
struct HttpError {
    status: StatusCode,
    code: &'static str,
    message: String,
    index: Option<usize>,
    field: Option<String>,
}

impl HttpError {
    fn new(status: StatusCode, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            status,
            code,
            message: message.into(),
            index: None,
            field: None,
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
        if let Some(field) = self.field {
            body.insert("field".into(), Value::String(field));
        }
        (self.status, Json(Value::Object(body))).into_response()
    }
}

pub fn build_router(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
) -> Result<Router, BuildError> {
    let runtime = FormRuntime::from_registry(storage_root.as_ref(), registry)?;
    Ok(Router::new()
        .route("/healthz", get(health))
        .route("/api/forms", post(forms))
        .with_state(Arc::new(runtime)))
}

async fn health() -> Json<Value> {
    Json(json!({"status": "ok"}))
}

async fn forms(
    State(runtime): State<Arc<FormRuntime>>,
    request: Request,
) -> Result<Response, HttpError> {
    let content_type = request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("")
        .to_owned();
    let payload = if content_type.starts_with("application/json") {
        let bytes = read_body(request, MAX_JSON_BYTES, "Request body exceeds 1 MiB").await?;
        serde_json::from_slice(&bytes).map_err(|error| {
            HttpError::new(StatusCode::BAD_REQUEST, "malformed_body", error.to_string())
        })?
    } else if content_type.starts_with("multipart/form-data") {
        let bytes = read_body(request, MAX_MULTIPART_BYTES, "Multipart body is too large").await?;
        parse_multipart(&content_type, bytes).await?
    } else {
        return Err(HttpError::new(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "unsupported_content_type",
            "Content-Type must be application/json or multipart/form-data",
        ));
    };
    tokio::task::spawn_blocking(move || runtime.submit(payload))
        .await
        .map_err(|_| {
            HttpError::new(
                StatusCode::INTERNAL_SERVER_ERROR,
                "storage_unavailable",
                "Form worker failed",
            )
        })?
        .map(|value| (StatusCode::CREATED, Json(value)).into_response())
        .map_err(core_error)
}

async fn read_body(
    request: Request,
    limit: usize,
    limit_message: &'static str,
) -> Result<Bytes, HttpError> {
    to_bytes(request.into_body(), limit).await.map_err(|error| {
        if error
            .source()
            .is_some_and(|source| source.is::<LengthLimitError>())
        {
            HttpError::new(
                StatusCode::PAYLOAD_TOO_LARGE,
                "body_too_large",
                limit_message,
            )
        } else {
            multipart_error(error)
        }
    })
}

fn core_error(error: FormError) -> HttpError {
    let status = match error.code() {
        "invalid_entity"
        | "unknown_type"
        | "unsupported_batch_routing"
        | "incompatible_storage"
        | "no_matching_type"
        | "schema_validation_failed"
        | "constraint_violation" => StatusCode::UNPROCESSABLE_ENTITY,
        _ => StatusCode::INTERNAL_SERVER_ERROR,
    };
    HttpError {
        status,
        code: error.code(),
        message: error.to_string(),
        index: error.index(),
        field: None,
    }
}

async fn parse_multipart(content_type: &str, bytes: Bytes) -> Result<Value, HttpError> {
    let boundary = multer::parse_boundary(content_type).map_err(multipart_error)?;
    let input = stream::once(async move { Ok::<Bytes, IoError>(bytes) });
    let mut multipart = multer::Multipart::new(input, boundary);
    let mut fields = Map::new();
    let mut files_by_field = BTreeMap::<String, Vec<Value>>::new();
    let mut files = 0;
    while let Some(field) = multipart.next_field().await.map_err(multipart_error)? {
        let name = field
            .name()
            .filter(|name| !name.is_empty())
            .ok_or_else(|| multipart_error("Form field requires a name"))?
            .to_owned();
        let Some(file_name) = field.file_name().map(str::to_owned) else {
            if files_by_field.contains_key(&name) {
                return Err(multipart_error(format!("'{name}' contains text and files")));
            }
            let value = field.text().await.map_err(multipart_error)?;
            fields.insert(name, Value::String(value));
            continue;
        };
        files += 1;
        if files > MAX_FILES {
            return Err(HttpError::new(
                StatusCode::PAYLOAD_TOO_LARGE,
                "body_too_large",
                "A form may contain at most 10 files",
            ));
        }
        if fields.contains_key(&name) {
            return Err(multipart_error(format!("'{name}' contains text and files")));
        }
        let media_type = field
            .content_type()
            .map(|value| value.essence_str().to_owned())
            .unwrap_or_else(|| "application/octet-stream".into());
        let contents = field.bytes().await.map_err(multipart_error)?;
        if contents.len() > MAX_FILE_BYTES {
            return Err(HttpError::new(
                StatusCode::PAYLOAD_TOO_LARGE,
                "body_too_large",
                format!("File exceeds 20 MiB: {file_name}"),
            ));
        }
        let parsed = extract_file(
            &contents,
            FileDescriptor {
                name: &file_name,
                media_type: &media_type,
            },
            MAX_FILE_BYTES,
        )
        .map_err(|error| {
            let status = match error.code() {
                "unsupported_input" => StatusCode::UNSUPPORTED_MEDIA_TYPE,
                "input_too_large" => StatusCode::PAYLOAD_TOO_LARGE,
                _ => StatusCode::UNPROCESSABLE_ENTITY,
            };
            let mut response = HttpError::new(status, error.code(), error.to_string());
            response.field = Some(name.clone());
            response
        })?;
        let meta = json!({
            "fileName": file_name,
            "mediaType": media_type,
            "sha256": format!("{:x}", <sha2::Sha256 as sha2::Digest>::digest(&contents)),
        });
        let file = match parsed {
            ParsedFile::Spreadsheet(tables) => {
                let tables = tables
                    .into_iter()
                    .map(|table| {
                        json!({
                            "name": table.name.unwrap_or_default(),
                            "columns": table.columns,
                            "rows": table.rows,
                        })
                    })
                    .collect::<Vec<_>>();
                json!({"meta": meta, "tables": tables})
            }
            ParsedFile::Workbook(sheets) => json!({"meta": meta, "tables": sheets}),
            ParsedFile::Pdf(layout) => json!({"meta": meta, "layout": layout}),
        };
        files_by_field.entry(name).or_default().push(file);
    }
    for (name, mut files) in files_by_field {
        let value = if files.len() == 1 {
            files.remove(0)
        } else {
            Value::Array(files)
        };
        fields.insert(name, value);
    }
    Ok(Value::Object(fields))
}

fn multipart_error(error: impl std::fmt::Display) -> HttpError {
    HttpError::new(StatusCode::BAD_REQUEST, "malformed_body", error.to_string())
}
