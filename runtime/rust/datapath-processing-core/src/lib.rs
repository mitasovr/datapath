use std::fmt;
use std::fs::{self, File};
use std::io::Cursor;
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use calamine::{open_workbook_auto_from_rs, open_workbook_from_rs, Data, Range, Reader, Xlsx};
use datapath_data_contracts::{
    Diagnostic, DiagnosticSeverity, Evidence, ExtractedCell, ExtractedColumn, ExtractedDataset,
    ExtractedRow as ContractRow, ExtractedTable as ContractTable, ExtractionStatus,
    ExtractorIdentity, ProviderIdentity, Quality, SemanticCandidate, SemanticRegistry,
    SemanticResolution, SemanticStatus, SourceFile,
};
use datapath_extract::{extract_native_pdf, LayoutDocument};
use rusqlite::{params, Connection, OptionalExtension, Row};
use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use thiserror::Error;
use uuid::Uuid;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Delimiter {
    Comma,
    Tab,
}

impl Delimiter {
    fn byte(self) -> u8 {
        match self {
            Self::Comma => b',',
            Self::Tab => b'\t',
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ExtractedTable {
    pub name: Option<String>,
    pub columns: Vec<String>,
    pub rows: Vec<Vec<Value>>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct FieldEvent {
    pub table_uuid: Uuid,
    pub row_uuid: Uuid,
    pub field: String,
    pub value: String,
}

impl FieldEvent {
    pub fn new(
        table_uuid: Uuid,
        row_uuid: Uuid,
        field: impl Into<String>,
        value: impl Into<String>,
    ) -> Self {
        Self {
            table_uuid,
            row_uuid,
            field: field.into(),
            value: value.into(),
        }
    }
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct ExtractionError {
    code: &'static str,
    message: String,
}

impl ExtractionError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            code: "extraction_failed",
            message: message.into(),
        }
    }

    fn coded(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    pub fn code(&self) -> &'static str {
        self.code
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct FileDescriptor<'a> {
    pub name: &'a str,
    pub media_type: &'a str,
}

#[derive(Clone, Debug, PartialEq)]
pub enum ParsedFile {
    Spreadsheet(Vec<ExtractedTable>),
    Pdf(LayoutDocument),
}

/// Resolve delimited uploads consistently for HTTP, queue workers and extractors.
pub fn delimited_extension(
    descriptor: FileDescriptor<'_>,
) -> Result<Option<&'static str>, ExtractionError> {
    let name = descriptor.name.to_ascii_lowercase();
    let suffix = name.rsplit_once('.').map(|(_, suffix)| suffix);
    let media = descriptor.media_type.split(';').next().unwrap_or("").trim();
    let mime = if media.eq_ignore_ascii_case("text/csv") {
        Some("csv")
    } else if media.eq_ignore_ascii_case("text/tab-separated-values") {
        Some("tsv")
    } else {
        None
    };
    let extension = match suffix {
        Some("csv") => Some("csv"),
        Some("tsv") => Some("tsv"),
        _ => None,
    };
    if mime.is_some() && suffix.is_some() && extension != mime
        || extension.is_some()
            && mime.is_none()
            && !["", "application/octet-stream", "text/plain"]
                .iter()
                .any(|generic| media.eq_ignore_ascii_case(generic))
    {
        return Err(ExtractionError::coded(
            "file_type_conflict",
            "Delimited file extension and media type disagree",
        ));
    }
    Ok(extension.or(mime))
}

pub fn extract_file(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    max_bytes: usize,
) -> Result<ParsedFile, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::coded(
            "input_too_large",
            "Input exceeds the size limit",
        ));
    }
    if let Some(extension) = delimited_extension(descriptor)? {
        let delimiter = if extension == "csv" {
            Delimiter::Comma
        } else {
            Delimiter::Tab
        };
        return extract_delimited(input, delimiter, max_bytes).map(ParsedFile::Spreadsheet);
    }
    let lower_name = descriptor.name.to_ascii_lowercase();
    if lower_name.ends_with(".xls")
        || lower_name.ends_with(".xlsx")
        || matches!(
            descriptor.media_type,
            "application/vnd.ms-excel"
                | "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    {
        return extract_workbook(input, max_bytes).map(ParsedFile::Spreadsheet);
    }
    if lower_name.ends_with(".pdf") || descriptor.media_type == "application/pdf" {
        return extract_native_pdf(input, Some(descriptor.name))
            .map(ParsedFile::Pdf)
            .map_err(|error| {
                let code = match error.code() {
                    "PDF_INVALID" => "pdf_invalid",
                    "PDF_TOO_LARGE" => "input_too_large",
                    _ => "pdf_unsupported",
                };
                ExtractionError::coded(code, error.to_string())
            });
    }
    Err(ExtractionError::coded(
        "unsupported_input",
        format!("No parser is available for file: {}", descriptor.name),
    ))
}

pub fn extract_dataset(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    max_bytes: usize,
) -> Result<ExtractedDataset, ExtractionError> {
    let parsed = extract_file(input, descriptor, max_bytes)?;
    let ParsedFile::Spreadsheet(tables) = parsed else {
        return Err(ExtractionError::coded(
            "dataset_requires_mapping",
            "PDF Layout IR requires a selected extraction format before semantic matching",
        ));
    };
    Ok(spreadsheet_dataset(input, descriptor, tables))
}

pub fn pipeline_extraction_from_parsed(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    parsed: ParsedFile,
) -> PipelineExtraction {
    match parsed {
        ParsedFile::Spreadsheet(tables) => PipelineExtraction::Dataset {
            dataset: spreadsheet_dataset(input, descriptor, tables),
        },
        ParsedFile::Pdf(layout) => PipelineExtraction::NeedsAgent {
            dataset: pdf_mapping_required_dataset(input, descriptor, &layout),
            analysis: serde_json::to_value(layout)
                .expect("LayoutDocument serialization is infallible"),
        },
    }
}

/// Project a validated PDF extraction into the table-role matching surface.
pub fn project_pdf_records(
    extraction: PipelineExtraction,
    format: &str,
    result: &datapath_extract::TableExtractionResult,
) -> PipelineExtraction {
    let PipelineExtraction::NeedsAgent {
        mut dataset,
        analysis,
    } = extraction
    else {
        return extraction;
    };
    if result.status != "accepted"
        || result.records.is_empty()
        || result.records.iter().any(|record| !record.is_object())
    {
        return PipelineExtraction::NeedsAgent { dataset, analysis };
    }
    let names: std::collections::BTreeSet<_> = result
        .records
        .iter()
        .flat_map(|record| record.as_object().expect("checked object").keys())
        .collect();
    let columns: Vec<_> = names
        .into_iter()
        .enumerate()
        .map(|(index, name)| ExtractedColumn {
            id: format!("c{index}"),
            index: index as u32,
            name: name.clone(),
        })
        .collect();
    let rows = result
        .records
        .iter()
        .enumerate()
        .map(|(index, record)| ContractRow {
            index: index as u64,
            cells: columns
                .iter()
                .map(|column| ExtractedCell {
                    column_id: column.id.clone(),
                    value: record[&column.name].clone(),
                    evidence: Vec::new(),
                })
                .collect(),
        })
        .collect();
    dataset.status = ExtractionStatus::Accepted;
    dataset.diagnostics.clear();
    dataset.quality.score = result.quality.score;
    dataset.tables.push(ContractTable {
        id: "document".into(),
        name: Some(format.into()),
        columns,
        rows,
    });
    PipelineExtraction::PdfDataset { dataset, analysis }
}

fn spreadsheet_dataset(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    tables: Vec<ExtractedTable>,
) -> ExtractedDataset {
    let delimited = delimited_extension(descriptor).ok().flatten().is_some();
    let tables = tables
        .into_iter()
        .enumerate()
        .map(|(table_index, table)| {
            let sheet = table
                .name
                .clone()
                .unwrap_or_else(|| format!("table-{}", table_index + 1));
            let columns = table
                .columns
                .iter()
                .enumerate()
                .map(|(index, name)| ExtractedColumn {
                    id: format!("c{index}"),
                    index: index as u32,
                    name: name.clone(),
                })
                .collect::<Vec<_>>();
            let rows = table
                .rows
                .into_iter()
                .enumerate()
                .map(|(row_index, row)| ContractRow {
                    index: row_index as u64,
                    cells: row
                        .into_iter()
                        .enumerate()
                        .map(|(column, value)| ExtractedCell {
                            column_id: format!("c{column}"),
                            value,
                            evidence: vec![Evidence::Spreadsheet {
                                sheet: sheet.clone(),
                                row: row_index as u64 + 2,
                                column: column as u64 + 1,
                            }],
                        })
                        .collect(),
                })
                .collect();
            ContractTable {
                id: format!("table-{}", table_index + 1),
                name: Some(sheet),
                columns,
                rows,
            }
        })
        .collect();
    ExtractedDataset {
        version: "extracted-dataset/v1".into(),
        source: SourceFile {
            sha256: format!("{:x}", Sha256::digest(input)),
            original_name: descriptor.name.into(),
            media_type: descriptor.media_type.into(),
            byte_size: input.len() as u64,
        },
        extractor: ExtractorIdentity {
            id: if delimited {
                "datapath-delimited"
            } else {
                "datapath-spreadsheet"
            }
            .into(),
            version: env!("CARGO_PKG_VERSION").into(),
            providers: vec![ProviderIdentity {
                id: if delimited { "csv" } else { "calamine" }.into(),
                version: if delimited { "1" } else { "0.31" }.into(),
            }],
        },
        status: ExtractionStatus::Accepted,
        tables,
        quality: Quality { score: 1.0 },
        diagnostics: Vec::new(),
    }
}

fn pdf_mapping_required_dataset(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    layout: &LayoutDocument,
) -> ExtractedDataset {
    let providers = layout
        .observations
        .iter()
        .map(|observation| ProviderIdentity {
            id: observation
                .provider
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or("unknown")
                .into(),
            version: observation
                .provider
                .get("version")
                .and_then(Value::as_str)
                .unwrap_or("unknown")
                .into(),
        })
        .fold(Vec::<ProviderIdentity>::new(), |mut providers, provider| {
            if !providers.contains(&provider) {
                providers.push(provider);
            }
            providers
        });
    ExtractedDataset {
        version: "extracted-dataset/v1".into(),
        source: SourceFile {
            sha256: format!("{:x}", Sha256::digest(input)),
            original_name: descriptor.name.into(),
            media_type: descriptor.media_type.into(),
            byte_size: input.len() as u64,
        },
        extractor: ExtractorIdentity {
            id: "datapath-pdf-layout".into(),
            version: env!("CARGO_PKG_VERSION").into(),
            providers,
        },
        status: ExtractionStatus::AmbiguousFormat,
        tables: Vec::new(),
        quality: Quality { score: 1.0 },
        diagnostics: vec![Diagnostic {
            code: "PDF_MAPPING_REQUIRED".into(),
            severity: DiagnosticSeverity::Info,
            message: "PDF Layout IR requires an extraction format mapping.".into(),
        }],
    }
}

pub fn extract_delimited(
    input: &[u8],
    delimiter: Delimiter,
    max_bytes: usize,
) -> Result<Vec<ExtractedTable>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new(
            "Delimited input exceeds the size limit",
        ));
    }
    let text = std::str::from_utf8(input)
        .map_err(|_| ExtractionError::new("Delimited input must be valid UTF-8"))?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    if text.is_empty() {
        return Ok(Vec::new());
    }
    if text.bytes().filter(|byte| *byte == b'"').count() % 2 != 0 {
        return Err(ExtractionError::new(
            "Delimited input contains an unterminated quoted field",
        ));
    }

    let mut reader = csv::ReaderBuilder::new()
        .delimiter(delimiter.byte())
        .has_headers(false)
        .flexible(true)
        .from_reader(text.as_bytes());
    let mut records = Vec::new();
    for record in reader.records() {
        let record = record.map_err(|error| ExtractionError::new(error.to_string()))?;
        records.push(
            record
                .iter()
                .map(|value| Value::String(value.to_owned()))
                .collect::<Vec<_>>(),
        );
    }
    if records.len() < 2 {
        return Ok(Vec::new());
    }

    let width = records.iter().map(Vec::len).max().unwrap_or(0);
    let mut columns = records
        .remove(0)
        .into_iter()
        .map(value_label)
        .collect::<Vec<_>>();
    for index in columns.len()..width {
        columns.push(format!("column_{}", index + 1));
    }
    for row in &mut records {
        row.resize(width, Value::String(String::new()));
    }
    Ok(vec![ExtractedTable {
        name: None,
        columns,
        rows: records,
    }])
}

pub fn extract_xlsx(
    input: &[u8],
    max_bytes: usize,
) -> Result<Vec<ExtractedTable>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new("XLSX input exceeds the size limit"));
    }
    let cursor = Cursor::new(input);
    let mut workbook: Xlsx<_> = open_workbook_from_rs(cursor)
        .map_err(|error| ExtractionError::new(format!("Invalid XLSX workbook: {error}")))?;
    extracted_tables(workbook.worksheets())
}

pub fn extract_workbook(
    input: &[u8],
    max_bytes: usize,
) -> Result<Vec<ExtractedTable>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new(
            "Workbook input exceeds the size limit",
        ));
    }
    let cursor = Cursor::new(input);
    let mut workbook = open_workbook_auto_from_rs(cursor)
        .map_err(|error| ExtractionError::new(format!("Invalid workbook: {error}")))?;
    extracted_tables(workbook.worksheets())
}

fn extracted_tables(
    worksheets: Vec<(String, Range<Data>)>,
) -> Result<Vec<ExtractedTable>, ExtractionError> {
    let mut tables = Vec::new();
    for (name, range) in worksheets {
        let mut rows = range
            .rows()
            .map(|row| {
                row.iter()
                    .map(workbook_cell_value)
                    .collect::<Result<Vec<_>, _>>()
            })
            .collect::<Result<Vec<_>, _>>()?;
        if rows.len() < 2 {
            continue;
        }
        let width = rows.iter().map(Vec::len).max().unwrap_or(0);
        let header = rows.remove(0);
        let mut columns = header.into_iter().map(value_label).collect::<Vec<_>>();
        columns.resize(width, String::new());
        for (index, column) in columns.iter_mut().enumerate() {
            if column.is_empty() {
                *column = format!("column_{}", index + 1);
            }
        }
        for row in &mut rows {
            row.resize(width, Value::Null);
        }
        tables.push(ExtractedTable {
            name: Some(name),
            columns,
            rows,
        });
    }
    Ok(tables)
}

fn workbook_cell_value(cell: &Data) -> Result<Value, ExtractionError> {
    match cell {
        Data::DateTime(value) => {
            let (year, month, day, hour, minute, second, millisecond) = value.to_ymd_hms_milli();
            if hour == 0 && minute == 0 && second == 0 && millisecond == 0 {
                Ok(Value::String(format!("{year:04}-{month:02}-{day:02}")))
            } else {
                Ok(Value::String(format!(
                    "{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}.{millisecond:03}"
                )))
            }
        }
        Data::Error(error) => Err(ExtractionError::new(format!(
            "XLSX cell contains an error: {error}"
        ))),
        Data::Empty => Ok(Value::Null),
        Data::Int(value) => Ok(Value::from(*value)),
        Data::Float(value) => Ok(Value::from(*value)),
        Data::String(value) => Ok(Value::String(value.clone())),
        Data::Bool(value) => Ok(Value::Bool(*value)),
        Data::DateTimeIso(value) | Data::DurationIso(value) => Ok(Value::String(value.clone())),
    }
}

fn value_label(value: Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::String(value) => value,
        value => value.to_string(),
    }
}

pub fn normalize_table(
    table: &ExtractedTable,
    row_ids: &[Uuid],
) -> Result<Vec<FieldEvent>, ExtractionError> {
    if table.rows.len() != row_ids.len() {
        return Err(ExtractionError::new(
            "Every extracted row must have exactly one UUID",
        ));
    }
    let Some(table_uuid) = row_ids.first().copied() else {
        return Ok(Vec::new());
    };
    let mut events = Vec::with_capacity(table.rows.len() * table.columns.len());
    for (row, row_uuid) in table.rows.iter().zip(row_ids.iter().copied()) {
        if row.len() != table.columns.len() {
            return Err(ExtractionError::new(
                "Every extracted row must match the column count",
            ));
        }
        for (field, value) in table.columns.iter().zip(row) {
            events.push(FieldEvent::new(
                table_uuid,
                row_uuid,
                field,
                value_label(value.clone()),
            ));
        }
    }
    Ok(events)
}

#[derive(Clone, Copy, Debug)]
pub struct AdoptRequest<'a> {
    pub resource_id: &'a str,
    pub source_path: &'a Path,
    pub original_name: &'a str,
    pub media_type: &'a str,
    pub idempotency_key: &'a str,
    pub now_ms: i64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum JobState {
    Queued,
    Running,
    Completed,
    Failed,
    Cancelled,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DomainStage {
    Pending,
    Extracting,
    Matching,
    NeedsAgent,
    NeedsInput,
    Validating,
    Publishing,
    Completed,
    Failed,
}

impl DomainStage {
    fn as_str(self) -> &'static str {
        match self {
            Self::Pending => "pending",
            Self::Extracting => "extracting",
            Self::Matching => "matching",
            Self::NeedsAgent => "needs_agent",
            Self::NeedsInput => "needs_input",
            Self::Validating => "validating",
            Self::Publishing => "publishing",
            Self::Completed => "completed",
            Self::Failed => "failed",
        }
    }

    fn parse(value: &str) -> rusqlite::Result<Self> {
        match value {
            "pending" => Ok(Self::Pending),
            "extracting" => Ok(Self::Extracting),
            "matching" => Ok(Self::Matching),
            "needs_agent" => Ok(Self::NeedsAgent),
            "needs_input" => Ok(Self::NeedsInput),
            "validating" => Ok(Self::Validating),
            "publishing" => Ok(Self::Publishing),
            "completed" => Ok(Self::Completed),
            "failed" => Ok(Self::Failed),
            _ => Err(rusqlite::Error::InvalidColumnType(
                0,
                "domain_stage".into(),
                rusqlite::types::Type::Text,
            )),
        }
    }
}

impl JobState {
    fn as_str(self) -> &'static str {
        match self {
            Self::Queued => "queued",
            Self::Running => "running",
            Self::Completed => "completed",
            Self::Failed => "failed",
            Self::Cancelled => "cancelled",
        }
    }

    fn parse(value: &str) -> rusqlite::Result<Self> {
        match value {
            "queued" => Ok(Self::Queued),
            "running" => Ok(Self::Running),
            "completed" => Ok(Self::Completed),
            "failed" => Ok(Self::Failed),
            "cancelled" => Ok(Self::Cancelled),
            _ => Err(rusqlite::Error::InvalidColumnType(
                0,
                "state".into(),
                rusqlite::types::Type::Text,
            )),
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Job {
    pub id: String,
    pub resource_id: String,
    pub relative_path: String,
    pub original_name: String,
    pub media_type: String,
    pub size_bytes: u64,
    pub sha256: String,
    pub state: JobState,
    pub attempt: u32,
    pub lease_owner: Option<String>,
    pub lease_expires_at: Option<i64>,
    pub last_error: Option<String>,
    pub analysis: Option<Value>,
    pub source_context: String,
    pub import_context: String,
    pub domain_stage: DomainStage,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AttentionItem {
    pub job_id: String,
    pub resource_id: String,
    pub media_type: String,
    pub stage: DomainStage,
    pub diagnostic_code: Option<String>,
    pub created_at: i64,
    pub updated_at: i64,
    pub revision: String,
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct QueueError {
    code: &'static str,
    message: String,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct WorkerFailure {
    message: String,
    retryable: bool,
}

impl WorkerFailure {
    pub fn retryable(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            retryable: true,
        }
    }

    pub fn terminal(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            retryable: false,
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum WorkerRun {
    Idle,
    Completed(String),
    Retried(String),
    Failed(String),
}

pub fn run_worker_once<F>(
    queue: &FileQueue,
    worker: &str,
    now_ms: i64,
    lease_ms: i64,
    process: F,
) -> Result<WorkerRun, QueueError>
where
    F: FnOnce(&Job) -> Result<(), WorkerFailure>,
{
    queue.recover_expired(now_ms)?;
    let Some(job) = queue.claim_next(worker, now_ms, lease_ms)? else {
        return Ok(WorkerRun::Idle);
    };
    match process(&job) {
        Ok(()) => {
            queue.complete(&job.id, worker, now_ms)?;
            Ok(WorkerRun::Completed(job.id))
        }
        Err(failure) => {
            queue.fail(&job.id, worker, &failure.message, failure.retryable, now_ms)?;
            Ok(if failure.retryable {
                WorkerRun::Retried(job.id)
            } else {
                WorkerRun::Failed(job.id)
            })
        }
    }
}

impl QueueError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    pub fn code(&self) -> &'static str {
        self.code
    }
}

pub struct FileQueue {
    root: PathBuf,
    connection: Mutex<Connection>,
}

pub trait DomainPipelineSteps {
    fn extract(&self, job: &Job) -> Result<PipelineExtraction, String>;
    fn match_source(&self, dataset: &ExtractedDataset) -> Result<SemanticResolution, String>;
    fn map_validate_publish(
        &self,
        dataset: &ExtractedDataset,
        selected: &SemanticCandidate,
    ) -> Result<PipelinePublication, String>;
}

#[derive(Clone, Debug, PartialEq)]
pub enum PipelinePublication {
    Published(Value),
    NeedsInput(Value),
}

#[derive(Clone, Debug, PartialEq)]
pub enum PipelineExtraction {
    Dataset {
        dataset: ExtractedDataset,
    },
    PdfDataset {
        dataset: ExtractedDataset,
        analysis: Value,
    },
    NeedsAgent {
        dataset: ExtractedDataset,
        analysis: Value,
    },
}

pub struct FilePipelineSteps<'a, F> {
    bytes: &'a [u8],
    descriptor: FileDescriptor<'a>,
    max_bytes: usize,
    semantic_registry: &'a SemanticRegistry,
    publisher: F,
}

impl<'a, F> FilePipelineSteps<'a, F> {
    pub fn new(
        bytes: &'a [u8],
        descriptor: FileDescriptor<'a>,
        max_bytes: usize,
        semantic_registry: &'a SemanticRegistry,
        publisher: F,
    ) -> Self {
        Self {
            bytes,
            descriptor,
            max_bytes,
            semantic_registry,
            publisher,
        }
    }
}

impl<F> DomainPipelineSteps for FilePipelineSteps<'_, F>
where
    F: Fn(&ExtractedDataset, &SemanticCandidate) -> Result<Value, String>,
{
    fn extract(&self, _job: &Job) -> Result<PipelineExtraction, String> {
        let parsed = extract_file(self.bytes, self.descriptor, self.max_bytes)
            .map_err(|error| error.to_string())?;
        Ok(pipeline_extraction_from_parsed(
            self.bytes,
            self.descriptor,
            parsed,
        ))
    }

    fn match_source(&self, dataset: &ExtractedDataset) -> Result<SemanticResolution, String> {
        Ok(self.semantic_registry.resolve(dataset))
    }

    fn map_validate_publish(
        &self,
        dataset: &ExtractedDataset,
        selected: &SemanticCandidate,
    ) -> Result<PipelinePublication, String> {
        (self.publisher)(dataset, selected).map(PipelinePublication::Published)
    }
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct PipelineError {
    code: &'static str,
    message: String,
}

impl PipelineError {
    pub fn code(&self) -> &'static str {
        self.code
    }
}

pub fn run_domain_pipeline(
    queue: &FileQueue,
    job_id: &str,
    steps: &impl DomainPipelineSteps,
    now_ms: i64,
) -> Result<Job, PipelineError> {
    let mut job = queue
        .get(job_id)
        .map_err(pipeline_storage_error)?
        .ok_or_else(|| pipeline_error("processing job does not exist"))?;
    if matches!(
        job.domain_stage,
        DomainStage::NeedsAgent | DomainStage::NeedsInput | DomainStage::Completed
    ) {
        return Ok(job);
    }
    if job.domain_stage == DomainStage::Pending {
        job = queue
            .transition_domain_stage(
                job_id,
                DomainStage::Pending,
                DomainStage::Extracting,
                now_ms,
            )
            .map_err(pipeline_storage_error)?;
    }
    if job.domain_stage == DomainStage::Publishing {
        return queue
            .transition_domain_stage(
                job_id,
                DomainStage::Publishing,
                DomainStage::Completed,
                now_ms,
            )
            .map_err(pipeline_storage_error);
    }
    let dataset = match queue
        .get_artifact(job_id, "extracted_dataset", "v1")
        .map_err(pipeline_storage_error)?
    {
        Some(dataset) => serde_json::from_value(dataset).map_err(pipeline_artifact_error)?,
        None => match steps.extract(&job) {
            Ok(extraction) => {
                let (dataset, analysis) = match extraction {
                    PipelineExtraction::Dataset { dataset } => (dataset, None),
                    PipelineExtraction::PdfDataset { dataset, analysis }
                    | PipelineExtraction::NeedsAgent { dataset, analysis } => {
                        (dataset, Some(analysis))
                    }
                };
                queue
                    .put_artifact(
                        job_id,
                        "extracted_dataset",
                        "v1",
                        &serde_json::to_value(&dataset).map_err(pipeline_artifact_error)?,
                        now_ms,
                    )
                    .map_err(pipeline_storage_error)?;
                if let Some(analysis) = analysis {
                    queue
                        .put_artifact(job_id, "layout_ir", "v1", &analysis, now_ms)
                        .map_err(pipeline_storage_error)?;
                }
                dataset
            }
            Err(message) => {
                let _ = queue.transition_domain_stage(
                    job_id,
                    DomainStage::Extracting,
                    DomainStage::Failed,
                    now_ms,
                );
                return Err(pipeline_error(message));
            }
        },
    };
    if job.domain_stage == DomainStage::Extracting {
        queue
            .transition_domain_stage(
                job_id,
                DomainStage::Extracting,
                DomainStage::Matching,
                now_ms,
            )
            .map_err(pipeline_storage_error)?;
    }
    let resolution = match queue
        .get_artifact(job_id, "semantic_resolution", "v1")
        .map_err(pipeline_storage_error)?
    {
        Some(resolution) => serde_json::from_value(resolution).map_err(pipeline_artifact_error)?,
        None => {
            let resolution = steps.match_source(&dataset).map_err(pipeline_error)?;
            queue
                .put_artifact(
                    job_id,
                    "semantic_resolution",
                    "v1",
                    &serde_json::to_value(&resolution).map_err(pipeline_artifact_error)?,
                    now_ms,
                )
                .map_err(pipeline_storage_error)?;
            resolution
        }
    };
    match resolution.status {
        SemanticStatus::NoMatch | SemanticStatus::Ambiguous => queue
            .transition_domain_stage(
                job_id,
                DomainStage::Matching,
                DomainStage::NeedsAgent,
                now_ms,
            )
            .map_err(pipeline_storage_error),
        SemanticStatus::Matched => {
            let selected = resolution.selected.as_ref().ok_or_else(|| {
                pipeline_artifact_error("matched semantic resolution has no selected format")
            })?;
            if job.domain_stage != DomainStage::Validating {
                queue
                    .transition_domain_stage(
                        job_id,
                        DomainStage::Matching,
                        DomainStage::Validating,
                        now_ms,
                    )
                    .map_err(pipeline_storage_error)?;
            }
            if queue
                .get_artifact(job_id, "publication_result", "v1")
                .map_err(pipeline_storage_error)?
                .is_some()
            {
                queue
                    .transition_domain_stage(
                        job_id,
                        DomainStage::Validating,
                        DomainStage::Publishing,
                        now_ms,
                    )
                    .map_err(pipeline_storage_error)?;
                return queue
                    .transition_domain_stage(
                        job_id,
                        DomainStage::Publishing,
                        DomainStage::Completed,
                        now_ms,
                    )
                    .map_err(pipeline_storage_error);
            }
            let publication = match steps.map_validate_publish(&dataset, selected) {
                Ok(PipelinePublication::Published(publication)) => publication,
                Ok(PipelinePublication::NeedsInput(resolution)) => {
                    queue
                        .put_artifact(job_id, "mapping_resolution", "v1", &resolution, now_ms)
                        .map_err(pipeline_storage_error)?;
                    return queue
                        .transition_domain_stage(
                            job_id,
                            DomainStage::Validating,
                            DomainStage::NeedsInput,
                            now_ms,
                        )
                        .map_err(pipeline_storage_error);
                }
                Err(message) => {
                    let _ = queue.transition_domain_stage(
                        job_id,
                        DomainStage::Validating,
                        DomainStage::Failed,
                        now_ms,
                    );
                    return Err(pipeline_error(message));
                }
            };
            queue
                .put_artifact(job_id, "publication_result", "v1", &publication, now_ms)
                .map_err(pipeline_storage_error)?;
            queue
                .transition_domain_stage(
                    job_id,
                    DomainStage::Validating,
                    DomainStage::Publishing,
                    now_ms,
                )
                .map_err(pipeline_storage_error)?;
            queue
                .transition_domain_stage(
                    job_id,
                    DomainStage::Publishing,
                    DomainStage::Completed,
                    now_ms,
                )
                .map_err(pipeline_storage_error)
        }
    }
}

pub fn run_stored_file_pipeline<F>(
    queue: &FileQueue,
    job_id: &str,
    max_bytes: usize,
    semantic_registry: &SemanticRegistry,
    publisher: F,
    now_ms: i64,
) -> Result<Job, PipelineError>
where
    F: Fn(&ExtractedDataset, &SemanticCandidate) -> Result<Value, String>,
{
    let job = queue
        .get(job_id)
        .map_err(pipeline_storage_error)?
        .ok_or_else(|| pipeline_error("processing job does not exist"))?;
    if matches!(
        job.domain_stage,
        DomainStage::NeedsAgent | DomainStage::NeedsInput | DomainStage::Completed
    ) {
        return Ok(job);
    }
    let bytes = queue.read_job_bytes(&job).map_err(pipeline_storage_error)?;
    let steps = FilePipelineSteps::new(
        &bytes,
        FileDescriptor {
            name: &job.original_name,
            media_type: &job.media_type,
        },
        max_bytes,
        semantic_registry,
        publisher,
    );
    run_domain_pipeline(queue, job_id, &steps, now_ms)
}

fn pipeline_error(message: impl Into<String>) -> PipelineError {
    PipelineError {
        code: "pipeline_failed",
        message: message.into(),
    }
}

fn pipeline_storage_error(error: impl std::fmt::Display) -> PipelineError {
    PipelineError {
        code: "pipeline_storage_failed",
        message: error.to_string(),
    }
}

fn pipeline_artifact_error(error: impl std::fmt::Display) -> PipelineError {
    PipelineError {
        code: "pipeline_artifact_invalid",
        message: error.to_string(),
    }
}

impl fmt::Debug for FileQueue {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("FileQueue")
            .field("root", &self.root)
            .finish_non_exhaustive()
    }
}

impl FileQueue {
    pub fn new(root: impl AsRef<Path>) -> Result<Self, QueueError> {
        let root = root.as_ref().to_path_buf();
        fs::create_dir_all(&root).map_err(storage_error)?;
        let connection = Connection::open(root.join("processing.sqlite")).map_err(storage_error)?;
        connection
            .execute_batch(
                "PRAGMA journal_mode = WAL;
                 PRAGMA synchronous = NORMAL;
                 PRAGMA busy_timeout = 2000;
                 PRAGMA foreign_keys = ON;
                 CREATE TABLE IF NOT EXISTS processing_jobs (
                   id TEXT PRIMARY KEY NOT NULL,
                   resource_id TEXT NOT NULL,
                   relative_path TEXT NOT NULL UNIQUE,
                   original_name TEXT NOT NULL,
                   media_type TEXT NOT NULL,
                   size_bytes INTEGER NOT NULL,
                   sha256 TEXT NOT NULL,
                   idempotency_key TEXT NOT NULL UNIQUE,
                   state TEXT NOT NULL CHECK (state IN ('queued','running','completed','failed','cancelled')),
                   attempt INTEGER NOT NULL DEFAULT 0,
                   lease_owner TEXT,
                   lease_expires_at INTEGER,
                   last_error TEXT,
                   analysis_json TEXT,
                   source_context TEXT NOT NULL DEFAULT '',
                   import_context TEXT NOT NULL DEFAULT '',
                   domain_stage TEXT NOT NULL DEFAULT 'pending',
                   created_at INTEGER NOT NULL,
                   updated_at INTEGER NOT NULL
                 );
                 CREATE INDEX IF NOT EXISTS processing_jobs_claim
                   ON processing_jobs(state, created_at, id);
                 CREATE TABLE IF NOT EXISTS processing_artifacts (
                   job_id TEXT NOT NULL,
                   kind TEXT NOT NULL,
                   version TEXT NOT NULL,
                   payload_json TEXT NOT NULL,
                   created_at INTEGER NOT NULL,
                   PRIMARY KEY (job_id, kind, version),
                   FOREIGN KEY (job_id) REFERENCES processing_jobs(id)
                 );",
            )
            .map_err(storage_error)?;
        let has_analysis = {
            let mut statement = connection
                .prepare("PRAGMA table_info(processing_jobs)")
                .map_err(storage_error)?;
            let columns = statement
                .query_map([], |row| row.get::<_, String>(1))
                .map_err(storage_error)?;
            let mut found = false;
            for column in columns {
                if column.map_err(storage_error)? == "analysis_json" {
                    found = true;
                }
            }
            found
        };
        if !has_analysis {
            connection
                .execute(
                    "ALTER TABLE processing_jobs ADD COLUMN analysis_json TEXT",
                    [],
                )
                .map_err(storage_error)?;
        }
        ensure_processing_column(&connection, "source_context", "TEXT NOT NULL DEFAULT ''")?;
        ensure_processing_column(&connection, "import_context", "TEXT NOT NULL DEFAULT ''")?;
        ensure_processing_column(
            &connection,
            "domain_stage",
            "TEXT NOT NULL DEFAULT 'pending'",
        )?;
        Ok(Self {
            root,
            connection: Mutex::new(connection),
        })
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn adopt_bytes(
        &self,
        resource_id: &str,
        original_name: &str,
        media_type: &str,
        contents: &[u8],
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        self.adopt_bytes_in_context(
            resource_id,
            "",
            "",
            original_name,
            media_type,
            contents,
            now_ms,
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub fn adopt_bytes_in_context(
        &self,
        resource_id: &str,
        source_context: &str,
        import_context: &str,
        original_name: &str,
        media_type: &str,
        contents: &[u8],
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        let digest = Sha256::digest(contents);
        let idempotency_key =
            format!("sha256:{digest:x}:source:{source_context}:import:{import_context}");
        if let Some(existing) = self.find_by_idempotency_key(&idempotency_key)? {
            return Ok(existing);
        }
        let staging = self.root.join(".staging");
        fs::create_dir_all(&staging).map_err(storage_error)?;
        let source_path = staging.join(Uuid::new_v4().to_string());
        fs::write(&source_path, contents).map_err(storage_error)?;
        let result = self.adopt_with_context(
            AdoptRequest {
                resource_id,
                source_path: &source_path,
                original_name,
                media_type,
                idempotency_key: &idempotency_key,
                now_ms,
            },
            source_context,
            import_context,
        );
        let _ = fs::remove_file(source_path);
        result
    }

    pub fn find_completed_for_source_instance(
        &self,
        resource_id: &str,
        import_context: &str,
        contents: &[u8],
        source_instance_id: &str,
    ) -> Result<Option<Job>, QueueError> {
        let digest = format!("{:x}", Sha256::digest(contents));
        let connection = self.lock_connection()?;
        let id = connection
            .query_row(
                "SELECT jobs.id
                 FROM processing_jobs AS jobs
                 JOIN processing_artifacts AS resolution
                   ON resolution.job_id = jobs.id
                  AND resolution.kind = 'resolution_input'
                  AND resolution.version = 'v1'
                 JOIN processing_artifacts AS publication
                   ON publication.job_id = jobs.id
                  AND publication.kind = 'publication_result'
                  AND publication.version = 'v1'
                 WHERE jobs.resource_id = ?1
                   AND jobs.import_context = ?2
                   AND jobs.sha256 = ?3
                   AND jobs.domain_stage = 'completed'
                   AND json_extract(resolution.payload_json, '$.sourceInstanceId') = ?4
                 ORDER BY jobs.created_at, jobs.rowid
                 LIMIT 1",
                params![resource_id, import_context, digest, source_instance_id],
                |row| row.get::<_, String>(0),
            )
            .optional()
            .map_err(storage_error)?;
        id.map(|id| query_job(&connection, &id))
            .transpose()
            .map(|job| job.flatten())
    }

    pub fn adopt(&self, request: AdoptRequest<'_>) -> Result<Job, QueueError> {
        self.adopt_with_context(request, "", "")
    }

    fn adopt_with_context(
        &self,
        request: AdoptRequest<'_>,
        source_context: &str,
        import_context: &str,
    ) -> Result<Job, QueueError> {
        validate_identifier(request.resource_id, "resource")?;
        validate_file_name(request.original_name)?;
        if request.idempotency_key.is_empty() {
            return Err(QueueError::new(
                "invalid_input",
                "Idempotency key must not be empty",
            ));
        }
        if let Some(existing) = self.find_by_idempotency_key(request.idempotency_key)? {
            return Ok(existing);
        }

        let id = Uuid::new_v4().to_string();
        let relative_path = format!(
            "resources/{}/incoming/{}-{}",
            request.resource_id, id, request.original_name
        );
        let final_path = self.root.join(&relative_path);
        let directory = final_path.parent().expect("adopted file has a parent");
        fs::create_dir_all(directory).map_err(storage_error)?;
        let temporary_path = directory.join(format!(".tmp-{id}"));
        let (size_bytes, sha256) = copy_and_hash(request.source_path, &temporary_path)?;
        if let Err(error) = fs::rename(&temporary_path, &final_path) {
            let _ = fs::remove_file(&temporary_path);
            return Err(storage_error(error));
        }
        sync_directory(directory)?;

        let insert_result = self.insert_job(
            &id,
            request,
            &relative_path,
            size_bytes,
            &sha256,
            source_context,
            import_context,
        );
        match insert_result {
            Ok(job) => Ok(job),
            Err(error) => {
                let existing = self.find_by_idempotency_key(request.idempotency_key)?;
                let _ = fs::remove_file(&final_path);
                existing.ok_or(error)
            }
        }
    }

    pub fn claim_next(
        &self,
        worker: &str,
        now_ms: i64,
        lease_ms: i64,
    ) -> Result<Option<Job>, QueueError> {
        if worker.is_empty() || lease_ms <= 0 {
            return Err(QueueError::new("invalid_input", "Invalid worker lease"));
        }
        let mut connection = self.lock_connection()?;
        let transaction = connection.transaction().map_err(storage_error)?;
        let id = transaction
            .query_row(
                "SELECT id FROM processing_jobs
                 WHERE state = 'queued'
                 ORDER BY created_at, rowid LIMIT 1",
                [],
                |row| row.get::<_, String>(0),
            )
            .optional()
            .map_err(storage_error)?;
        let Some(id) = id else {
            transaction.commit().map_err(storage_error)?;
            return Ok(None);
        };
        transaction
            .execute(
                "UPDATE processing_jobs
                 SET state = 'running', attempt = attempt + 1,
                     lease_owner = ?1, lease_expires_at = ?2, updated_at = ?3
                 WHERE id = ?4 AND state = 'queued'",
                params![worker, now_ms + lease_ms, now_ms, id],
            )
            .map_err(storage_error)?;
        let job = query_job(&transaction, &id)?.expect("claimed job exists");
        transaction.commit().map_err(storage_error)?;
        Ok(Some(job))
    }

    pub fn complete(&self, id: &str, worker: &str, now_ms: i64) -> Result<Job, QueueError> {
        self.finish_running(id, worker, JobState::Completed, None, now_ms)
    }

    pub fn fail(
        &self,
        id: &str,
        worker: &str,
        message: &str,
        retryable: bool,
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        self.finish_running(
            id,
            worker,
            if retryable {
                JobState::Queued
            } else {
                JobState::Failed
            },
            Some(message),
            now_ms,
        )
    }

    pub fn cancel(&self, id: &str, now_ms: i64) -> Result<Job, QueueError> {
        let connection = self.lock_connection()?;
        let changed = connection
            .execute(
                "UPDATE processing_jobs
                 SET state = 'cancelled', lease_owner = NULL,
                     lease_expires_at = NULL, updated_at = ?1
                 WHERE id = ?2 AND state IN ('queued', 'running')",
                params![now_ms, id],
            )
            .map_err(storage_error)?;
        if changed != 1 {
            return Err(invalid_transition(id));
        }
        query_job(&connection, id)?.ok_or_else(|| invalid_transition(id))
    }

    pub fn recover_expired(&self, now_ms: i64) -> Result<usize, QueueError> {
        self.lock_connection()?
            .execute(
                "UPDATE processing_jobs
                 SET state = 'queued', lease_owner = NULL,
                     lease_expires_at = NULL, updated_at = ?1
                 WHERE state = 'running' AND lease_expires_at <= ?1",
                params![now_ms],
            )
            .map_err(storage_error)
    }

    pub fn get(&self, id: &str) -> Result<Option<Job>, QueueError> {
        let connection = self.lock_connection()?;
        query_job(&connection, id)
    }

    pub fn read_job_bytes(&self, job: &Job) -> Result<Vec<u8>, QueueError> {
        let relative = safe_relative_path(Path::new(&job.relative_path))?;
        fs::read(self.root.join(relative)).map_err(storage_error)
    }

    pub fn job_count(&self) -> Result<u64, QueueError> {
        self.lock_connection()?
            .query_row("SELECT count(*) FROM processing_jobs", [], |row| row.get(0))
            .map_err(storage_error)
    }

    pub fn upload_summaries(&self, resource: &str) -> Result<Vec<Value>, QueueError> {
        let connection = self.lock_connection()?;
        let mut statement = connection
            .prepare(
                "SELECT id, original_name, state, domain_stage, created_at
             FROM processing_jobs WHERE resource_id=?1
             ORDER BY created_at DESC, id DESC LIMIT 100",
            )
            .map_err(storage_error)?;
        let rows = statement
            .query_map([resource], |row| {
                let name: String = row.get(1)?;
                Ok(serde_json::json!({
                    "jobId": row.get::<_, String>(0)?,
                    "name": name.rsplit(['/', '\\']).next().unwrap_or_default(),
                    "state": row.get::<_, String>(2)?,
                    "stage": row.get::<_, String>(3)?,
                    "createdAt": row.get::<_, i64>(4)?,
                }))
            })
            .map_err(storage_error)?;
        rows.collect::<Result<Vec<_>, _>>().map_err(storage_error)
    }

    pub fn attention_items(&self) -> Result<Vec<AttentionItem>, QueueError> {
        let connection = self.lock_connection()?;
        let mut statement = connection
            .prepare(
                "SELECT id, resource_id, media_type, domain_stage, analysis_json,
                        created_at, updated_at
                 FROM processing_jobs
                 WHERE domain_stage IN ('needs_agent', 'needs_input')
                   AND state IN ('queued', 'running')
                 ORDER BY updated_at, id",
            )
            .map_err(storage_error)?;
        let rows = statement
            .query_map([], |row| {
                let job_id = row.get::<_, String>(0)?;
                let resource_id = row.get::<_, String>(1)?;
                let media_type = row.get::<_, String>(2)?;
                let stage_source = row.get::<_, String>(3)?;
                let analysis_source = row.get::<_, Option<String>>(4)?;
                let created_at = row.get::<_, i64>(5)?;
                let updated_at = row.get::<_, i64>(6)?;
                let stage = DomainStage::parse(&stage_source)?;
                let diagnostic_code = analysis_source
                    .as_deref()
                    .and_then(|source| serde_json::from_str::<Value>(source).ok())
                    .and_then(|analysis| {
                        analysis
                            .get("resolution")
                            .and_then(Value::as_str)
                            .and_then(safe_attention_code)
                            .map(str::to_owned)
                    });
                let revision = attention_revision(
                    &job_id,
                    &stage_source,
                    updated_at,
                    diagnostic_code.as_deref(),
                );
                Ok(AttentionItem {
                    job_id,
                    resource_id,
                    media_type,
                    stage,
                    diagnostic_code,
                    created_at,
                    updated_at,
                    revision,
                })
            })
            .map_err(storage_error)?;
        rows.collect::<Result<Vec<_>, _>>().map_err(storage_error)
    }

    pub fn resume_attention(
        &self,
        id: &str,
        expected_revision: &str,
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        let mut connection = self.lock_connection()?;
        let transaction = connection.transaction().map_err(storage_error)?;
        let current = transaction
            .query_row(
                "SELECT domain_stage, analysis_json, updated_at
                 FROM processing_jobs WHERE id = ?1",
                [id],
                |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, Option<String>>(1)?,
                        row.get::<_, i64>(2)?,
                    ))
                },
            )
            .optional()
            .map_err(storage_error)?
            .ok_or_else(|| QueueError::new("not_found", "processing job does not exist"))?;
        let stage = DomainStage::parse(&current.0).map_err(storage_error)?;
        if !matches!(stage, DomainStage::NeedsAgent | DomainStage::NeedsInput) {
            return Err(QueueError::new(
                "not_actionable",
                "processing job is not awaiting attention",
            ));
        }
        let diagnostic_code = current
            .1
            .as_deref()
            .and_then(|source| serde_json::from_str::<Value>(source).ok())
            .and_then(|analysis| {
                analysis
                    .get("resolution")
                    .and_then(Value::as_str)
                    .and_then(safe_attention_code)
                    .map(str::to_owned)
            });
        let revision = attention_revision(id, &current.0, current.2, diagnostic_code.as_deref());
        if revision != expected_revision {
            return Err(QueueError::new(
                "revision_conflict",
                "processing attention revision changed",
            ));
        }
        transaction
            .execute(
                "DELETE FROM processing_artifacts
                 WHERE job_id = ?1 AND kind IN ('semantic_resolution', 'mapping_resolution', 'publication_result', 'resolution_input')",
                [id],
            )
            .map_err(storage_error)?;
        let changed = transaction
            .execute(
                "UPDATE processing_jobs SET domain_stage = 'matching', updated_at = ?1
                 WHERE id = ?2 AND domain_stage = ?3",
                params![now_ms, id, current.0],
            )
            .map_err(storage_error)?;
        if changed != 1 {
            return Err(invalid_transition(id));
        }
        transaction.commit().map_err(storage_error)?;
        query_job(&connection, id)?.ok_or_else(|| invalid_transition(id))
    }

    pub fn transition_domain_stage(
        &self,
        id: &str,
        expected: DomainStage,
        next: DomainStage,
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        if !valid_domain_transition(expected, next) {
            return Err(invalid_transition(id));
        }
        let connection = self.lock_connection()?;
        let changed = connection
            .execute(
                "UPDATE processing_jobs SET domain_stage = ?1, updated_at = ?2
                 WHERE id = ?3 AND domain_stage = ?4",
                params![next.as_str(), now_ms, id, expected.as_str()],
            )
            .map_err(storage_error)?;
        if changed != 1 {
            return Err(invalid_transition(id));
        }
        query_job(&connection, id)?.ok_or_else(|| invalid_transition(id))
    }

    pub fn put_artifact(
        &self,
        job_id: &str,
        kind: &str,
        version: &str,
        payload: &Value,
        now_ms: i64,
    ) -> Result<(), QueueError> {
        validate_identifier(kind, "artifact kind")?;
        if version.is_empty() {
            return Err(QueueError::new(
                "invalid_input",
                "Artifact version must not be empty",
            ));
        }
        let encoded = serde_json::to_string(payload).map_err(input_error)?;
        let connection = self.lock_connection()?;
        let existing = connection
            .query_row(
                "SELECT payload_json FROM processing_artifacts
                 WHERE job_id = ?1 AND kind = ?2 AND version = ?3",
                params![job_id, kind, version],
                |row| row.get::<_, String>(0),
            )
            .optional()
            .map_err(storage_error)?;
        if let Some(existing) = existing {
            return if existing == encoded {
                Ok(())
            } else {
                Err(QueueError::new(
                    "artifact_conflict",
                    "Immutable artifact already exists with another payload",
                ))
            };
        }
        connection
            .execute(
                "INSERT INTO processing_artifacts
                 (job_id, kind, version, payload_json, created_at)
                 VALUES (?1, ?2, ?3, ?4, ?5)",
                params![job_id, kind, version, encoded, now_ms],
            )
            .map_err(storage_error)?;
        Ok(())
    }

    pub fn get_artifact(
        &self,
        job_id: &str,
        kind: &str,
        version: &str,
    ) -> Result<Option<Value>, QueueError> {
        let encoded = self
            .lock_connection()?
            .query_row(
                "SELECT payload_json FROM processing_artifacts
                 WHERE job_id = ?1 AND kind = ?2 AND version = ?3",
                params![job_id, kind, version],
                |row| row.get::<_, String>(0),
            )
            .optional()
            .map_err(storage_error)?;
        encoded
            .map(|value| serde_json::from_str(&value).map_err(storage_error))
            .transpose()
    }

    pub fn record_analysis(
        &self,
        id: &str,
        analysis: &Value,
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        let encoded = serde_json::to_string(analysis).map_err(input_error)?;
        let connection = self.lock_connection()?;
        let changed = connection
            .execute(
                "UPDATE processing_jobs SET analysis_json = ?1, updated_at = ?2 WHERE id = ?3",
                params![encoded, now_ms, id],
            )
            .map_err(storage_error)?;
        if changed != 1 {
            return Err(QueueError::new("not_found", format!("Unknown job: {id}")));
        }
        query_job(&connection, id)?
            .ok_or_else(|| QueueError::new("not_found", format!("Unknown job: {id}")))
    }

    fn finish_running(
        &self,
        id: &str,
        worker: &str,
        state: JobState,
        error: Option<&str>,
        now_ms: i64,
    ) -> Result<Job, QueueError> {
        let connection = self.lock_connection()?;
        let changed = connection
            .execute(
                "UPDATE processing_jobs
                 SET state = ?1, lease_owner = NULL, lease_expires_at = NULL,
                     last_error = ?2, updated_at = ?3
                 WHERE id = ?4 AND state = 'running' AND lease_owner = ?5",
                params![state.as_str(), error, now_ms, id, worker],
            )
            .map_err(storage_error)?;
        if changed != 1 {
            return Err(invalid_transition(id));
        }
        query_job(&connection, id)?.ok_or_else(|| invalid_transition(id))
    }

    #[allow(clippy::too_many_arguments)]
    fn insert_job(
        &self,
        id: &str,
        request: AdoptRequest<'_>,
        relative_path: &str,
        size_bytes: u64,
        sha256: &str,
        source_context: &str,
        import_context: &str,
    ) -> Result<Job, QueueError> {
        let connection = self.lock_connection()?;
        connection
            .execute(
                "INSERT INTO processing_jobs (
                   id, resource_id, relative_path, original_name, media_type,
                   size_bytes, sha256, idempotency_key, state, created_at, updated_at,
                   source_context, import_context, domain_stage
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, 'queued', ?9, ?9,
                           ?10, ?11, 'pending')",
                params![
                    id,
                    request.resource_id,
                    relative_path,
                    request.original_name,
                    request.media_type,
                    size_bytes,
                    sha256,
                    request.idempotency_key,
                    request.now_ms,
                    source_context,
                    import_context,
                ],
            )
            .map_err(storage_error)?;
        query_job(&connection, id)?
            .ok_or_else(|| QueueError::new("storage_unavailable", "Inserted job could not be read"))
    }

    fn find_by_idempotency_key(&self, key: &str) -> Result<Option<Job>, QueueError> {
        self.lock_connection()?
            .query_row(
                "SELECT id, resource_id, relative_path, original_name, media_type,
                        size_bytes, sha256, state, attempt, lease_owner,
                        lease_expires_at, last_error, analysis_json,
                        source_context, import_context, domain_stage
                 FROM processing_jobs WHERE idempotency_key = ?1",
                params![key],
                job_from_row,
            )
            .optional()
            .map_err(storage_error)
    }

    fn lock_connection(&self) -> Result<std::sync::MutexGuard<'_, Connection>, QueueError> {
        self.connection
            .lock()
            .map_err(|_| QueueError::new("storage_unavailable", "Queue lock is unavailable"))
    }
}

fn safe_attention_code(value: &str) -> Option<&str> {
    matches!(
        value,
        "unknown_format"
            | "ambiguous_format"
            | "low_quality"
            | "invalid_output"
            | "provider_failure"
            | "no_match"
            | "ambiguous"
    )
    .then_some(value)
}

fn query_job(connection: &Connection, id: &str) -> Result<Option<Job>, QueueError> {
    connection
        .query_row(
            "SELECT id, resource_id, relative_path, original_name, media_type,
                    size_bytes, sha256, state, attempt, lease_owner,
                    lease_expires_at, last_error, analysis_json,
                    source_context, import_context, domain_stage
             FROM processing_jobs WHERE id = ?1",
            params![id],
            job_from_row,
        )
        .optional()
        .map_err(storage_error)
}

fn job_from_row(row: &Row<'_>) -> rusqlite::Result<Job> {
    Ok(Job {
        id: row.get(0)?,
        resource_id: row.get(1)?,
        relative_path: row.get(2)?,
        original_name: row.get(3)?,
        media_type: row.get(4)?,
        size_bytes: row.get(5)?,
        sha256: row.get(6)?,
        state: JobState::parse(&row.get::<_, String>(7)?)?,
        attempt: row.get(8)?,
        lease_owner: row.get(9)?,
        lease_expires_at: row.get(10)?,
        last_error: row.get(11)?,
        analysis: row
            .get::<_, Option<String>>(12)?
            .map(|value| serde_json::from_str(&value))
            .transpose()
            .map_err(|error| {
                rusqlite::Error::FromSqlConversionFailure(
                    12,
                    rusqlite::types::Type::Text,
                    Box::new(error),
                )
            })?,
        source_context: row.get(13)?,
        import_context: row.get(14)?,
        domain_stage: DomainStage::parse(&row.get::<_, String>(15)?)?,
    })
}

fn copy_and_hash(source: &Path, destination: &Path) -> Result<(u64, String), QueueError> {
    let mut input = File::open(source).map_err(input_error)?;
    let mut output = File::create(destination).map_err(storage_error)?;
    let mut hasher = Sha256::new();
    let mut size = 0_u64;
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        let count = input.read(&mut buffer).map_err(input_error)?;
        if count == 0 {
            break;
        }
        output.write_all(&buffer[..count]).map_err(storage_error)?;
        hasher.update(&buffer[..count]);
        size += count as u64;
    }
    output.sync_all().map_err(storage_error)?;
    Ok((size, format!("{:x}", hasher.finalize())))
}

fn sync_directory(directory: &Path) -> Result<(), QueueError> {
    File::open(directory)
        .and_then(|file| file.sync_all())
        .map_err(storage_error)
}

fn validate_identifier(value: &str, label: &str) -> Result<(), QueueError> {
    let mut characters = value.chars();
    let valid = characters
        .next()
        .is_some_and(|character| character == '_' || character.is_ascii_alphabetic())
        && characters.all(|character| character == '_' || character.is_ascii_alphanumeric());
    if valid {
        Ok(())
    } else {
        Err(QueueError::new(
            "invalid_input",
            format!("Invalid {label} identifier: {value}"),
        ))
    }
}

fn validate_file_name(value: &str) -> Result<(), QueueError> {
    let path = Path::new(value);
    let mut components = path.components();
    let valid = !value.is_empty()
        && matches!(components.next(), Some(Component::Normal(_)))
        && components.next().is_none();
    if valid {
        Ok(())
    } else {
        Err(QueueError::new(
            "invalid_input",
            format!("Invalid file name: {value}"),
        ))
    }
}

fn safe_relative_path(path: &Path) -> Result<PathBuf, QueueError> {
    if path.as_os_str().is_empty()
        || path.is_absolute()
        || path
            .components()
            .any(|component| !matches!(component, Component::Normal(_)))
    {
        return Err(QueueError::new(
            "invalid_input",
            "Stored processing path is not a safe relative path",
        ));
    }
    Ok(path.to_path_buf())
}

fn ensure_processing_column(
    connection: &Connection,
    name: &str,
    declaration: &str,
) -> Result<(), QueueError> {
    let mut statement = connection
        .prepare("PRAGMA table_info(processing_jobs)")
        .map_err(storage_error)?;
    let columns = statement
        .query_map([], |row| row.get::<_, String>(1))
        .map_err(storage_error)?;
    for column in columns {
        if column.map_err(storage_error)? == name {
            return Ok(());
        }
    }
    connection
        .execute(
            &format!("ALTER TABLE processing_jobs ADD COLUMN {name} {declaration}"),
            [],
        )
        .map_err(storage_error)?;
    Ok(())
}

fn valid_domain_transition(current: DomainStage, next: DomainStage) -> bool {
    matches!(
        (current, next),
        (DomainStage::Pending, DomainStage::Extracting)
            | (
                DomainStage::Extracting,
                DomainStage::Matching | DomainStage::Failed
            )
            | (
                DomainStage::Matching,
                DomainStage::NeedsAgent
                    | DomainStage::NeedsInput
                    | DomainStage::Validating
                    | DomainStage::Failed
            )
            | (
                DomainStage::NeedsAgent | DomainStage::NeedsInput,
                DomainStage::Matching | DomainStage::Failed
            )
            | (
                DomainStage::Validating,
                DomainStage::NeedsInput | DomainStage::Publishing | DomainStage::Failed
            )
            | (
                DomainStage::Publishing,
                DomainStage::Completed | DomainStage::Failed
            )
    )
}

fn attention_revision(
    job_id: &str,
    stage: &str,
    updated_at: i64,
    diagnostic_code: Option<&str>,
) -> String {
    format!(
        "{:x}",
        Sha256::digest(
            format!(
                "{job_id}\0{stage}\0{updated_at}\0{}",
                diagnostic_code.unwrap_or_default()
            )
            .as_bytes()
        )
    )
}

fn invalid_transition(id: &str) -> QueueError {
    QueueError::new(
        "invalid_transition",
        format!("Job {id} is not in the required state or lease"),
    )
}

fn input_error(error: impl fmt::Display) -> QueueError {
    QueueError::new("invalid_input", error.to_string())
}

fn storage_error(error: impl fmt::Display) -> QueueError {
    QueueError::new("storage_unavailable", error.to_string())
}
