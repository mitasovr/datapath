use std::fmt;
use std::fs::{self, File};
use std::io::Cursor;
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use calamine::{open_workbook_from_rs, Data, Reader, Xlsx};
use rusqlite::{params, Connection, OptionalExtension, Row};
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
    pub rows: Vec<Vec<String>>,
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
    message: String,
}

impl ExtractionError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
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
        records.push(record.iter().map(str::to_owned).collect::<Vec<_>>());
    }
    if records.len() < 2 {
        return Ok(Vec::new());
    }

    let width = records.iter().map(Vec::len).max().unwrap_or(0);
    let mut columns = records.remove(0);
    for index in columns.len()..width {
        columns.push(format!("column_{}", index + 1));
    }
    for row in &mut records {
        row.resize(width, String::new());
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
    let mut tables = Vec::new();
    for (name, range) in workbook.worksheets() {
        let mut rows = range
            .rows()
            .map(|row| {
                row.iter()
                    .map(xlsx_cell_value)
                    .collect::<Result<Vec<_>, _>>()
            })
            .collect::<Result<Vec<_>, _>>()?;
        if rows.len() < 2 {
            continue;
        }
        let width = rows.iter().map(Vec::len).max().unwrap_or(0);
        let mut columns = rows.remove(0);
        columns.resize(width, String::new());
        for (index, column) in columns.iter_mut().enumerate() {
            if column.is_empty() {
                *column = format!("column_{}", index + 1);
            }
        }
        for row in &mut rows {
            row.resize(width, String::new());
        }
        tables.push(ExtractedTable {
            name: Some(name),
            columns,
            rows,
        });
    }
    Ok(tables)
}

fn xlsx_cell_value(cell: &Data) -> Result<String, ExtractionError> {
    match cell {
        Data::DateTime(value) => {
            let (year, month, day, hour, minute, second, millisecond) = value.to_ymd_hms_milli();
            if hour == 0 && minute == 0 && second == 0 && millisecond == 0 {
                Ok(format!("{year:04}-{month:02}-{day:02}"))
            } else {
                Ok(format!(
                    "{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}.{millisecond:03}"
                ))
            }
        }
        Data::Error(error) => Err(ExtractionError::new(format!(
            "XLSX cell contains an error: {error}"
        ))),
        value => Ok(value.to_string()),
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
            events.push(FieldEvent::new(table_uuid, row_uuid, field, value));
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
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct QueueError {
    code: &'static str,
    message: String,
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
                   created_at INTEGER NOT NULL,
                   updated_at INTEGER NOT NULL
                 );
                 CREATE INDEX IF NOT EXISTS processing_jobs_claim
                   ON processing_jobs(state, created_at, id);",
            )
            .map_err(storage_error)?;
        Ok(Self {
            root,
            connection: Mutex::new(connection),
        })
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn adopt(&self, request: AdoptRequest<'_>) -> Result<Job, QueueError> {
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

        let insert_result = self.insert_job(&id, request, &relative_path, size_bytes, &sha256);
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

    pub fn job_count(&self) -> Result<u64, QueueError> {
        self.lock_connection()?
            .query_row("SELECT count(*) FROM processing_jobs", [], |row| row.get(0))
            .map_err(storage_error)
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

    fn insert_job(
        &self,
        id: &str,
        request: AdoptRequest<'_>,
        relative_path: &str,
        size_bytes: u64,
        sha256: &str,
    ) -> Result<Job, QueueError> {
        let connection = self.lock_connection()?;
        connection
            .execute(
                "INSERT INTO processing_jobs (
                   id, resource_id, relative_path, original_name, media_type,
                   size_bytes, sha256, idempotency_key, state, created_at, updated_at
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, 'queued', ?9, ?9)",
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
                        lease_expires_at, last_error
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

fn query_job(connection: &Connection, id: &str) -> Result<Option<Job>, QueueError> {
    connection
        .query_row(
            "SELECT id, resource_id, relative_path, original_name, media_type,
                    size_bytes, sha256, state, attempt, lease_owner,
                    lease_expires_at, last_error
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
