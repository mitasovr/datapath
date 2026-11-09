use std::collections::HashMap;
use std::fs;
use std::io::Error as IoError;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

use axum::body::{to_bytes, Bytes};
use axum::extract::{Query, Request, State};
use axum::http::{header, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use datapath_data_contracts::{
    ensure_transaction_publication_schema, reconcile_transactions_with_sources,
    replace_transaction_snapshot_sqlite, validate_contract_mapping_sqlite, ContractMappingRegistry,
    ContractMappingStatus, ExtractedDataset, MappingValidationStatus, SemanticCandidate,
    SemanticDiagnostic, SemanticRegistry, SemanticResolution, SemanticStatus, SqlAssertionSet,
    StableContractRegistry, TransactionCandidate, TransactionV1,
};
use datapath_extract::{FormatRegistry, RegistryStatus, TableInput};
pub use datapath_form_core::{
    load_registry, DataTypeRegistry, RegistryBuildError as BuildError, RegistryDataType,
    RegistryLoadError, RegistrySourceInstanceBinding, RegistryStorage, RegistryView,
};
use datapath_form_core::{FormError, FormRuntime};
use datapath_processing_core::{
    delimited_extension, extract_file, pipeline_extraction_from_parsed, project_pdf_records,
    run_domain_pipeline, run_worker_once, DomainPipelineSteps, FileDescriptor, FileQueue, Job,
    ParsedFile, PipelineExtraction, PipelinePublication, WorkerFailure, WorkerRun,
};
use futures_util::stream;
use rusqlite::OptionalExtension;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use uuid::Uuid;

const MAX_JSON_BYTES: usize = 1024 * 1024;
const MAX_MULTIPART_BYTES: usize = 201 * 1024 * 1024;
const MAX_FILE_BYTES: usize = 20 * 1024 * 1024;
const MAX_FILES: usize = 10;

#[derive(Clone)]
struct ApiState {
    runtime: Arc<FormRuntime>,
    registry: Arc<DataTypeRegistry>,
    storage_root: PathBuf,
    resources: Arc<HashMap<String, String>>,
    formats: Option<Arc<FormatRegistry>>,
    semantics: Option<Arc<SemanticRegistry>>,
    contracts: Option<Arc<ContractPipelineRegistries>>,
    queue: Option<Arc<FileQueue>>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct ProcessingContextQuery {
    job_id: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct ProcessingUploadsQuery {
    resource_id: String,
    job_id: Option<String>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct ProcessingResumeRequest {
    job_id: String,
    revision: String,
    source_instance_id: Option<String>,
}

#[derive(Debug, thiserror::Error)]
pub enum ProcessingBuildError {
    #[error(transparent)]
    Form(#[from] BuildError),
    #[error("failed to initialize file queue: {0}")]
    Queue(String),
    #[error("failed to initialize transaction publication: {0}")]
    Publication(String),
}

#[derive(Debug, thiserror::Error)]
pub enum ExtractionRegistryLoadError {
    #[error("failed to read extraction registry: {0}")]
    Read(#[from] std::io::Error),
    #[error("failed to compile extraction registry: {0:?}")]
    Compile(Vec<datapath_extract::FormatDiagnostic>),
}

#[derive(Debug, thiserror::Error)]
pub enum SemanticRegistryLoadError {
    #[error("failed to read semantic registry: {0}")]
    Read(#[from] std::io::Error),
    #[error("failed to parse semantic registry: {0}")]
    Parse(#[from] serde_json::Error),
    #[error("failed to compile semantic registry: {0:?}")]
    Compile(Vec<SemanticDiagnostic>),
}

#[derive(Debug, thiserror::Error)]
pub enum ContractRegistryLoadError {
    #[error("failed to read contract registry: {0}")]
    Read(#[from] std::io::Error),
    #[error("failed to parse contract registry: {0}")]
    Parse(#[from] serde_json::Error),
    #[error("failed to compile contract registry: {0}")]
    Compile(String),
}

pub struct ContractAssertionRegistry {
    sets: HashMap<(String, String), SqlAssertionSet>,
}

pub struct ContractPipelineRegistries {
    mappings: ContractMappingRegistry,
    contracts: StableContractRegistry,
    assertions: ContractAssertionRegistry,
    storage_root: Option<PathBuf>,
    storage_paths: HashMap<String, String>,
}

impl ContractPipelineRegistries {
    pub fn new(
        mappings: ContractMappingRegistry,
        contracts: StableContractRegistry,
        assertions: ContractAssertionRegistry,
    ) -> Self {
        Self {
            mappings,
            contracts,
            assertions,
            storage_root: None,
            storage_paths: HashMap::new(),
        }
    }

    pub fn with_storage(
        mut self,
        storage_root: impl AsRef<Path>,
        registry: &DataTypeRegistry,
    ) -> Result<Self, String> {
        for entry in registry.values() {
            if entry.storage.driver != "sqlite" {
                return Err(format!(
                    "unsupported storage driver: {}",
                    entry.storage.driver
                ));
            }
            match self.storage_paths.get(&entry.resource_id) {
                Some(path) if path != &entry.storage.path => {
                    return Err(format!(
                        "resource {} uses multiple SQLite paths",
                        entry.resource_id
                    ));
                }
                Some(_) => {}
                None => {
                    self.storage_paths
                        .insert(entry.resource_id.clone(), entry.storage.path.clone());
                }
            }
        }
        self.storage_root = Some(storage_root.as_ref().to_path_buf());
        Ok(self)
    }

    fn publish_active_mapping(
        &self,
        mapping: &datapath_data_contracts::ContractMapping,
        submission: &Value,
        source: Option<(&str, &str)>,
    ) -> Result<Value, String> {
        let import_id = submission["uuid"].as_str().ok_or("missing import UUID")?;
        if mapping.target_contract.id == "transactions" && mapping.target_contract.version == "v1" {
            self.publish_transaction_imports(mapping, &[import_id], source, false)
        } else {
            self.publish_contract_rows(mapping, import_id)
        }
    }

    fn publish_contract_rows(
        &self,
        mapping: &datapath_data_contracts::ContractMapping,
        import_id: &str,
    ) -> Result<Value, String> {
        let root = self
            .storage_root
            .as_ref()
            .ok_or("contract pipeline storage is not configured")?;
        let path = self
            .storage_paths
            .get(&mapping.resource_id)
            .ok_or_else(|| format!("no storage for resource {}", mapping.resource_id))?;
        let mut db = rusqlite::Connection::open(root.join(&mapping.resource_id).join(path))
            .map_err(|error| error.to_string())?;
        let tx = db
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|error| error.to_string())?;
        ensure_contract_publication_schema(&tx).map_err(|error| error.to_string())?;
        self.scope_publication_view(&tx, mapping)?;
        let rows = self.validate_publication_candidate(&tx, mapping, import_id)?;
        if rows.is_empty() {
            return Err("contract mapping produced no rows for this import".into());
        }
        let contract = &mapping.target_contract;
        let revision = mapping.mapping_revision().revision_id;
        let rows_json = serde_json::to_string(&rows).map_err(|error| error.to_string())?;
        tx.execute(
            "DELETE FROM published_contract_rows
             WHERE contract_id=?1 AND contract_version=?2 AND import_id=?3",
            rusqlite::params![contract.id, contract.version, import_id],
        )
        .map_err(|error| error.to_string())?;
        tx.execute(
            "INSERT INTO published_contract_rows
             SELECT ?1, ?2, ?3, key, ?4, value FROM json_each(?5)",
            rusqlite::params![
                contract.id,
                contract.version,
                import_id,
                revision,
                rows_json
            ],
        )
        .map_err(|error| error.to_string())?;
        tx.commit().map_err(|error| error.to_string())?;
        Ok(json!({
            "contract": format!("{}/{}", contract.id, contract.version),
            "mappingRevision": revision,
            "validatedRows": rows.len(),
            "storageMode": "snapshot",
        }))
    }

    /// Explicitly revalidate a reviewed set of raw imports under one mapping revision.
    pub fn rebuild_transaction_history(
        &self,
        revision: &str,
        import_ids: &[String],
    ) -> Result<Value, String> {
        if import_ids.is_empty() || import_ids.iter().any(|id| Uuid::parse_str(id).is_err()) {
            return Err("expected a nonempty list of import UUIDs".into());
        }
        let mapping = self
            .mappings
            .publication_mapping(revision)
            .ok_or("unknown publication mapping revision")?;
        let ids = import_ids.iter().map(String::as_str).collect::<Vec<_>>();
        self.publish_transaction_imports(mapping, &ids, None, true)
    }

    fn publish_transaction_imports(
        &self,
        mapping: &datapath_data_contracts::ContractMapping,
        import_ids: &[&str],
        source: Option<(&str, &str)>,
        preserve_existing: bool,
    ) -> Result<Value, String> {
        let root = self
            .storage_root
            .as_ref()
            .ok_or_else(|| "contract pipeline storage is not configured".to_owned())?;
        let relative = self
            .storage_paths
            .get(&mapping.resource_id)
            .ok_or_else(|| format!("no storage for resource {}", mapping.resource_id))?;
        let mut connection =
            rusqlite::Connection::open(root.join(&mapping.resource_id).join(relative))
                .map_err(|error| error.to_string())?;
        let transaction = connection
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|error| error.to_string())?;
        ensure_transaction_publication_schema(&transaction).map_err(|error| error.to_string())?;
        if preserve_existing {
            transaction
                .execute_batch(
                    "CREATE TEMP TABLE previous_publication_keys AS
                SELECT provider_id, subject_id, unique_key FROM published_transactions",
                )
                .map_err(|error| error.to_string())?;
        }
        self.stage_transaction_imports(
            &transaction,
            mapping,
            import_ids,
            source,
            preserve_existing,
        )?;
        let rows = self.replace_publication(&transaction, mapping)?;
        if preserve_existing {
            let lost_key: bool = transaction
                .query_row(
                    "SELECT EXISTS(SELECT * FROM previous_publication_keys EXCEPT
                 SELECT provider_id, subject_id, unique_key FROM published_transactions)",
                    [],
                    |row| row.get(0),
                )
                .map_err(|error| error.to_string())?;
            if lost_key {
                return Err("history rebuild would remove existing transaction keys".into());
            }
        }
        transaction.commit().map_err(|error| error.to_string())?;
        Ok(json!({
            "contract": "transactions/v1",
            "mappingRevision": mapping.mapping_revision().revision_id,
            "validatedRows": rows,
            "storageMode": "snapshot",
        }))
    }

    /// Upgrade the bundled banking resource before it accepts new imports.
    pub fn migrate_banking_statement_timezones(&self) -> Result<(), String> {
        const MIGRATION: &str = "banking-statement-timezones-v1";
        let revisions = [
            "banking:bulgarian_statement_transactions:8",
            "banking:icard_web_history_pdf:2",
            "banking:icard_mobile_monthly_pdf:2",
        ];
        let mut mappings: Vec<_> = revisions
            .iter()
            .filter_map(|revision| self.mappings.publication_mapping(revision))
            .collect();
        if mappings.len() != revisions.len() {
            return Ok(());
        }
        mappings.extend(
            self.mappings
                .publication_mapping("banking:bank_delimited_transactions:1"),
        );
        let root = self
            .storage_root
            .as_ref()
            .ok_or("storage is not configured")?;
        let relative = self
            .storage_paths
            .get("banking")
            .ok_or("banking storage is missing")?;
        let mut connection = rusqlite::Connection::open(root.join("banking").join(relative))
            .map_err(|error| error.to_string())?;
        let transaction = connection
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|error| error.to_string())?;
        ensure_transaction_publication_schema(&transaction).map_err(|error| error.to_string())?;
        transaction
            .execute_batch(
                "CREATE TABLE IF NOT EXISTS bank_import_migrations (id TEXT PRIMARY KEY)",
            )
            .map_err(|error| error.to_string())?;
        let applied: bool = transaction
            .query_row(
                "SELECT EXISTS (SELECT 1 FROM bank_import_migrations WHERE id=?1)",
                [MIGRATION],
                |row| row.get(0),
            )
            .map_err(|error| error.to_string())?;
        if applied {
            return Ok(());
        }
        let inputs = {
            let mut statement = transaction.prepare(
                "SELECT import_id, rows_json FROM transaction_publication_inputs ORDER BY import_id",
            ).map_err(|error| error.to_string())?;
            let records = statement
                .query_map([], |row| {
                    Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
                })
                .map_err(|error| error.to_string())?;
            records
                .collect::<Result<Vec<_>, _>>()
                .map_err(|error| error.to_string())?
        };
        let business_rows = |db: &rusqlite::Connection| -> Result<Vec<String>, String> {
            let mut statement = db
                .prepare(
                    "SELECT json_array(provider_id, subject_id, value, currency,
                   json_extract(payload_json,'$.source_unique_key'),
                   json_extract(payload_json,'$.description'),
                   json_extract(payload_json,'$.details'))
                 FROM published_transactions ORDER BY 1",
                )
                .map_err(|error| error.to_string())?;
            let rows = statement
                .query_map([], |row| row.get(0))
                .map_err(|error| error.to_string())?;
            rows.collect::<Result<_, _>>()
                .map_err(|error| error.to_string())
        };
        let before = business_rows(&transaction)?;
        let mut final_mapping = None;
        for (id, normalized) in inputs {
            let previous: Vec<TransactionV1> =
                serde_json::from_str(&normalized).map_err(|error| error.to_string())?;
            let format = &previous
                .first()
                .ok_or("accepted import has no rows")?
                .provenance;
            let mapping = mappings
                .iter()
                .find(|mapping| {
                    mapping.source_format.id == format.source_format_id
                        && mapping.source_format.version == format.source_format_version
                })
                .ok_or("accepted import has no timezone migration mapping")?;
            let (tables, zone): (String, Option<String>) = transaction
                .query_row(
                    "SELECT tables, statement_timezone FROM bank_statement_imports WHERE uuid=?1",
                    [&id],
                    |row| Ok((row.get(0)?, row.get(1)?)),
                )
                .map_err(|error| error.to_string())?;
            let tables: Value = serde_json::from_str(&tables).map_err(|error| error.to_string())?;
            let mut fields = Map::new();
            fields.insert("tables".into(), tables);
            fields.insert(
                "statement_timezone".into(),
                Value::String(zone.unwrap_or_else(|| "Europe/Sofia".into())),
            );
            normalize_statement_times(&mut fields)?;
            transaction.execute(
                "UPDATE bank_statement_imports SET statement_timezone=?2, statement_times=?3 WHERE uuid=?1",
                rusqlite::params![id, fields["statement_timezone"].as_str(), fields["statement_times"].to_string()],
            ).map_err(|error| error.to_string())?;
            self.stage_transaction_imports(&transaction, mapping, &[&id], None, true)?;
            final_mapping = Some(mapping);
        }
        if let Some(mapping) = final_mapping {
            self.replace_publication(&transaction, mapping)?;
            if business_rows(&transaction)? != before {
                return Err(
                    "timezone migration changed transaction business fields or multiplicity".into(),
                );
            }
        }
        transaction
            .execute(
                "UPDATE bank_source_instances SET statement_timezone='Europe/Sofia'
             WHERE provider_id='icard' AND statement_timezone IS NULL",
                [],
            )
            .map_err(|error| error.to_string())?;
        transaction
            .execute(
                "INSERT INTO bank_import_migrations VALUES (?1)",
                [MIGRATION],
            )
            .map_err(|error| error.to_string())?;
        transaction.commit().map_err(|error| error.to_string())
    }

    fn scope_publication_view(
        &self,
        transaction: &rusqlite::Transaction<'_>,
        mapping: &datapath_data_contracts::ContractMapping,
    ) -> Result<(), String> {
        let view = format!("\"{}\"", mapping.view.replace('"', "\"\""));
        // Scope both the contract read and its assertions to this submission.
        // Retained raw records from failed or unresolved imports are not candidates.
        transaction
            .execute_batch(
                "CREATE TEMP TABLE IF NOT EXISTS publication_candidate_id (id TEXT NOT NULL)",
            )
            .map_err(|error| error.to_string())?;
        transaction
            .execute_batch(&format!(
                "CREATE TEMP VIEW IF NOT EXISTS {view} AS SELECT * FROM main.{view}
                 WHERE id IN (SELECT id FROM publication_candidate_id)"
            ))
            .map_err(|error| error.to_string())?;
        Ok(())
    }

    fn validate_publication_candidate(
        &self,
        transaction: &rusqlite::Transaction<'_>,
        mapping: &datapath_data_contracts::ContractMapping,
        import_id: &str,
    ) -> Result<Vec<Value>, String> {
        let assertions = self
            .assertions
            .get(&mapping.resource_id, &mapping.view)
            .ok_or_else(|| format!("no assertions for mapping view {}", mapping.view))?;
        transaction
            .execute("DELETE FROM publication_candidate_id", [])
            .map_err(|error| error.to_string())?;
        transaction
            .execute(
                "INSERT INTO publication_candidate_id VALUES (?1)",
                [import_id],
            )
            .map_err(|error| error.to_string())?;
        let validation =
            validate_contract_mapping_sqlite(transaction, mapping, &self.contracts, assertions)
                .map_err(|error| error.to_string())?;
        if validation.status != MappingValidationStatus::Accepted {
            return Err(format!(
                "contract mapping validation failed: {}",
                validation.diagnostics.join("; ")
            ));
        }
        Ok(validation.rows)
    }

    fn stage_transaction_imports(
        &self,
        transaction: &rusqlite::Transaction<'_>,
        mapping: &datapath_data_contracts::ContractMapping,
        import_ids: &[&str],
        source: Option<(&str, &str)>,
        preserve_existing: bool,
    ) -> Result<(), String> {
        self.scope_publication_view(transaction, mapping)?;
        if mapping.target_contract.id != "transactions" || mapping.target_contract.version != "v1" {
            return Err(format!(
                "unsupported stable contract: {}/{}",
                mapping.target_contract.id, mapping.target_contract.version
            ));
        }
        for import_id in import_ids {
            let rows = self.validate_publication_candidate(transaction, mapping, import_id)?;
            if preserve_existing
                && (rows.is_empty()
                    || rows.iter().any(|row| {
                        row["provenance"]["source_format_id"].as_str()
                            != Some(mapping.source_format.id.as_str())
                            || row["provenance"]["source_format_version"].as_str()
                                != Some(mapping.source_format.version.as_str())
                    }))
            {
                return Err("historical import has no rows for the selected mapping".into());
            }
            if let Some((sha256, original_name)) = source {
                let filename = original_name.rsplit(['/', '\\']).next().unwrap_or_default();
                if let Some(row) = rows
                    .iter()
                    .find(|row| row["provenance"]["source_file_sha256"].as_str() == Some(sha256))
                {
                    transaction
                    .execute(
                        "INSERT OR IGNORE INTO transaction_import_files VALUES (?1, ?2, ?3, ?4)",
                        rusqlite::params![
                            row["provider_id"].as_str(),
                            row["subject_id"].as_str(),
                            sha256,
                            filename
                        ],
                    )
                    .map_err(|error| error.to_string())?;
                }
            }
            let rows_json = serde_json::to_string(&rows).map_err(|error| error.to_string())?;
            transaction
                .execute(
                    "INSERT INTO transaction_publication_inputs VALUES (?1, ?2)
                 ON CONFLICT(import_id) DO UPDATE SET rows_json = excluded.rows_json",
                    rusqlite::params![import_id, rows_json],
                )
                .map_err(|error| error.to_string())?;
        }

        Ok(())
    }

    fn replace_publication(
        &self,
        transaction: &rusqlite::Transaction<'_>,
        mapping: &datapath_data_contracts::ContractMapping,
    ) -> Result<usize, String> {
        let assertions = self
            .assertions
            .get(&mapping.resource_id, &mapping.view)
            .ok_or_else(|| format!("no assertions for mapping view {}", mapping.view))?;
        let mut rows = Vec::new();
        {
            let mut statement = transaction
                .prepare("SELECT rows_json FROM transaction_publication_inputs")
                .map_err(|error| error.to_string())?;
            let payloads = statement
                .query_map([], |row| row.get::<_, String>(0))
                .map_err(|error| error.to_string())?;
            for payload in payloads {
                rows.extend(
                    serde_json::from_str::<Vec<TransactionV1>>(
                        &payload.map_err(|error| error.to_string())?,
                    )
                    .map_err(|error| error.to_string())?,
                );
            }
        }
        let mut sources = std::collections::BTreeSet::new();
        let rows = reconcile_transactions_with_sources(
            rows.into_iter()
                .map(|transaction| TransactionCandidate {
                    source_batch_id: format!(
                        "{}:{}",
                        transaction.provenance.source_file_sha256, transaction.id
                    ),
                    transaction,
                })
                .collect(),
            |row| {
                self.mappings
                    .uses_transaction_type_anchor(&mapping.resource_id, &row.provenance)
            },
            |row| {
                sources.insert((
                    row.provider_id.clone(),
                    row.subject_id.clone(),
                    row.unique_key.clone(),
                    row.provenance.source_file_sha256.clone(),
                    row.provenance.source_format_id.clone(),
                ));
            },
        )
        .map_err(|error| error.to_string())?;
        let revision = mapping.mapping_revision();
        replace_transaction_snapshot_sqlite(
            &transaction,
            &revision,
            &rows,
            &self.contracts,
            assertions,
        )
        .map_err(|error| error.to_string())?;
        transaction
            .execute("DELETE FROM transaction_publication_sources", [])
            .map_err(|error| error.to_string())?;
        {
            let mut insert = transaction
                .prepare("INSERT INTO transaction_publication_sources VALUES (?1, ?2, ?3, ?4, ?5)")
                .map_err(|error| error.to_string())?;
            for (provider, subject, key, sha256, format) in sources {
                insert
                    .execute(rusqlite::params![provider, subject, key, sha256, format])
                    .map_err(|error| error.to_string())?;
            }
        }
        Ok(rows.len())
    }
}

impl ContractAssertionRegistry {
    pub fn get(&self, resource_id: &str, view: &str) -> Option<&SqlAssertionSet> {
        self.sets.get(&(resource_id.to_owned(), view.to_owned()))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ContractAssertionRegistryDocument {
    version: u32,
    sets: Vec<ContractAssertionRegistryEntry>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct ContractAssertionRegistryEntry {
    resource_id: String,
    id: String,
    declaration: Value,
}

pub fn load_extraction_registry(
    path: impl AsRef<Path>,
) -> Result<FormatRegistry, ExtractionRegistryLoadError> {
    let source = fs::read_to_string(path)?;
    FormatRegistry::from_compiled_json(&source).map_err(ExtractionRegistryLoadError::Compile)
}

pub fn load_semantic_registry(
    path: impl AsRef<Path>,
) -> Result<datapath_data_contracts::SemanticRegistry, SemanticRegistryLoadError> {
    let value = serde_json::from_slice(&fs::read(path)?)?;
    datapath_data_contracts::SemanticRegistry::from_value(value)
        .map_err(SemanticRegistryLoadError::Compile)
}

pub fn load_contract_mapping_registry(
    path: impl AsRef<Path>,
) -> Result<ContractMappingRegistry, ContractRegistryLoadError> {
    let value = serde_json::from_slice(&fs::read(path)?)?;
    ContractMappingRegistry::from_value(value)
        .map_err(|diagnostics| ContractRegistryLoadError::Compile(diagnostics.join("; ")))
}

pub fn load_stable_contract_registry(
    path: impl AsRef<Path>,
) -> Result<StableContractRegistry, ContractRegistryLoadError> {
    let value = serde_json::from_slice(&fs::read(path)?)?;
    StableContractRegistry::from_value(value)
        .map_err(|diagnostics| ContractRegistryLoadError::Compile(format!("{diagnostics:?}")))
}

pub fn load_contract_assertion_registry(
    path: impl AsRef<Path>,
) -> Result<ContractAssertionRegistry, ContractRegistryLoadError> {
    let document: ContractAssertionRegistryDocument = serde_json::from_slice(&fs::read(path)?)?;
    if document.version != 1 {
        return Err(ContractRegistryLoadError::Compile(
            "contract assertion registry version must be 1".into(),
        ));
    }
    let mut sets = HashMap::new();
    for entry in document.sets {
        let assertion = SqlAssertionSet::from_value(entry.declaration)
            .map_err(|error| ContractRegistryLoadError::Compile(error.to_string()))?;
        let key = (entry.resource_id, assertion.view().to_owned());
        if entry.id.is_empty() || sets.insert(key, assertion).is_some() {
            return Err(ContractRegistryLoadError::Compile(
                "contract assertion identity must be non-empty and unique by resource/view".into(),
            ));
        }
    }
    Ok(ContractAssertionRegistry { sets })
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
    build_state(registry, storage_root, None, None, None, None).map(router)
}

pub fn build_router_with_processing(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
    formats: FormatRegistry,
) -> Result<Router, ProcessingBuildError> {
    let queue = FileQueue::new(storage_root.as_ref().join("processing"))
        .map_err(|error| ProcessingBuildError::Queue(error.to_string()))?;
    Ok(router(build_state(
        registry,
        storage_root,
        Some(Arc::new(formats)),
        None,
        None,
        Some(Arc::new(queue)),
    )?))
}

pub fn build_router_with_processing_registries(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
    formats: FormatRegistry,
    semantics: SemanticRegistry,
) -> Result<Router, ProcessingBuildError> {
    let queue = FileQueue::new(storage_root.as_ref().join("processing"))
        .map_err(|error| ProcessingBuildError::Queue(error.to_string()))?;
    Ok(router(build_state(
        registry,
        storage_root,
        Some(Arc::new(formats)),
        Some(Arc::new(semantics)),
        None,
        Some(Arc::new(queue)),
    )?))
}

fn ensure_contract_publication_schema(db: &rusqlite::Connection) -> rusqlite::Result<()> {
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS published_contract_rows (
        contract_id TEXT NOT NULL,
        contract_version TEXT NOT NULL,
        import_id TEXT NOT NULL,
        row_index INTEGER NOT NULL,
        mapping_revision TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        PRIMARY KEY (contract_id, contract_version, import_id, row_index)
    )",
    )
}

pub fn build_router_with_contract_pipeline(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
    formats: FormatRegistry,
    semantics: SemanticRegistry,
    contracts: ContractPipelineRegistries,
) -> Result<Router, ProcessingBuildError> {
    let queue = FileQueue::new(storage_root.as_ref().join("processing"))
        .map_err(|error| ProcessingBuildError::Queue(error.to_string()))?;
    let state = build_state(
        registry,
        storage_root,
        Some(Arc::new(formats)),
        Some(Arc::new(semantics)),
        Some(Arc::new(contracts)),
        Some(Arc::new(queue)),
    )?;
    if let Some(contracts) = &state.contracts {
        contracts
            .migrate_banking_statement_timezones()
            .map_err(ProcessingBuildError::Publication)?;
        for (resource_id, relative) in &contracts.storage_paths {
            let connection =
                rusqlite::Connection::open(state.storage_root.join(resource_id).join(relative))
                    .map_err(|error| ProcessingBuildError::Publication(error.to_string()))?;
            ensure_contract_publication_schema(&connection)
                .map_err(|error| ProcessingBuildError::Publication(error.to_string()))?;
            ensure_transaction_publication_schema(&connection)
                .map_err(|error| ProcessingBuildError::Publication(error.to_string()))?;
        }
    }
    Ok(router(state))
}

fn build_state(
    registry: DataTypeRegistry,
    storage_root: impl AsRef<Path>,
    formats: Option<Arc<FormatRegistry>>,
    semantics: Option<Arc<SemanticRegistry>>,
    contracts: Option<Arc<ContractPipelineRegistries>>,
    queue: Option<Arc<FileQueue>>,
) -> Result<ApiState, BuildError> {
    let resources = registry
        .values()
        .map(|entry| (entry.type_name.clone(), entry.resource_id.clone()))
        .collect();
    let runtime = FormRuntime::from_registry(storage_root.as_ref(), registry.clone())?;
    let state = ApiState {
        runtime: Arc::new(runtime),
        registry: Arc::new(registry),
        storage_root: storage_root.as_ref().to_path_buf(),
        resources: Arc::new(resources),
        formats,
        semantics,
        contracts,
        queue,
    };
    Ok(state)
}

fn router(state: ApiState) -> Router {
    Router::new()
        .route("/healthz", get(health))
        .route("/api/processing/attention", get(processing_attention))
        .route("/api/processing/context", get(processing_context))
        .route("/api/processing/uploads", get(processing_uploads))
        .route("/api/processing/resume", post(processing_resume))
        .route("/api/forms", post(forms))
        .with_state(state)
}

async fn health() -> Json<Value> {
    Json(json!({"status": "ok"}))
}

async fn processing_attention(State(state): State<ApiState>) -> Result<Json<Value>, HttpError> {
    let queue = state.queue.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Processing queue is not configured",
        )
    })?;
    let items = queue.attention_items().map_err(storage_http_error)?;
    Ok(Json(json!({"status": "ok", "items": items})))
}

fn resolve_source_instance(
    state: &ApiState,
    import_type: &str,
    source_instance_id: &str,
) -> Result<Map<String, Value>, HttpError> {
    if Uuid::parse_str(source_instance_id).is_err() {
        return Err(HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_source_instance",
            "source instance id must be a UUID",
        ));
    }
    let import = state.registry.get(import_type).ok_or_else(|| {
        HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "unknown_type",
            format!("Unknown form type: {import_type}"),
        )
    })?;
    let binding = import.source_instance.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "source_instance_unsupported",
            format!("Form type {import_type} does not declare a source instance binding"),
        )
    })?;
    let source = state.registry.get(&binding.type_name).ok_or_else(|| {
        HttpError::new(
            StatusCode::INTERNAL_SERVER_ERROR,
            "invalid_resource",
            "source instance binding refers to an unknown data type",
        )
    })?;
    if source.resource_id != import.resource_id
        || source.storage.driver != "sqlite"
        || source.storage.path != import.storage.path
    {
        return Err(HttpError::new(
            StatusCode::INTERNAL_SERVER_ERROR,
            "invalid_resource",
            "source instance binding must use the import type's SQLite storage",
        ));
    }
    let valid_identifier = |value: &str| {
        !value.is_empty()
            && value
                .bytes()
                .all(|byte| byte == b'_' || byte.is_ascii_alphanumeric())
    };
    if !valid_identifier(&source.table)
        || !valid_identifier(&binding.id_field)
        || binding
            .snapshot_fields
            .iter()
            .any(|(target, source)| !valid_identifier(target) || !valid_identifier(source))
    {
        return Err(HttpError::new(
            StatusCode::INTERNAL_SERVER_ERROR,
            "invalid_resource",
            "source instance binding contains an invalid identifier",
        ));
    }
    let mut snapshot_fields = binding.snapshot_fields.iter().collect::<Vec<_>>();
    snapshot_fields.sort_by(|left, right| left.0.cmp(right.0));
    let selected = snapshot_fields
        .iter()
        .map(|(_, source)| format!("\"{source}\""))
        .collect::<Vec<_>>()
        .join(", ");
    let connection = rusqlite::Connection::open(
        state
            .storage_root
            .join(&source.resource_id)
            .join(&source.storage.path),
    )
    .map_err(storage_http_error)?;
    let values = connection
        .query_row(
            &format!(
                "SELECT {selected} FROM \"{}\" WHERE uuid = ?1",
                source.table
            ),
            [source_instance_id],
            |row| {
                (0..snapshot_fields.len())
                    .map(|index| row.get::<_, String>(index))
                    .collect::<Result<Vec<_>, _>>()
            },
        )
        .optional()
        .map_err(storage_http_error)?
        .ok_or_else(|| {
            HttpError::new(
                StatusCode::UNPROCESSABLE_ENTITY,
                "source_instance_not_found",
                "source instance does not exist",
            )
        })?;
    let mut snapshot = Map::new();
    snapshot.insert(
        binding.id_field.clone(),
        Value::String(source_instance_id.to_owned()),
    );
    for ((target, _), value) in snapshot_fields.into_iter().zip(values) {
        if value.trim().is_empty() {
            return Err(HttpError::new(
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_source_instance",
                "source instance contains an empty required snapshot field",
            ));
        }
        snapshot.insert(target.clone(), Value::String(value));
    }
    Ok(snapshot)
}

fn normalize_statement_times(fields: &mut Map<String, Value>) -> Result<(), String> {
    let zone = fields
        .get("statement_timezone")
        .and_then(Value::as_str)
        .ok_or("statement timezone is required")?;
    let timezone = jiff::tz::TimeZone::get(zone).map_err(|error| error.to_string())?;
    let rows = fields
        .get("tables")
        .and_then(Value::as_array)
        .ok_or("statement rows are missing")?;
    let mut times = Map::new();
    for row in rows {
        let local_time = if let Some(value) = row["occurredAt"].as_str() {
            value.to_owned()
        } else {
            format!(
                "{} {}",
                row["date"].as_str().ok_or("missing statement date")?,
                row["time"].as_str().ok_or("missing statement time")?
            )
        };
        if times.contains_key(&local_time) {
            continue;
        }
        let instant = match local_time.parse::<jiff::Timestamp>() {
            Ok(instant) => instant,
            Err(_) => {
                let local = jiff::civil::DateTime::strptime("%d.%m.%Y %H:%M", &local_time)
                    .map_err(|error| error.to_string())?;
                timezone
                    .to_ambiguous_timestamp(local)
                    .unambiguous()
                    .map_err(|error| error.to_string())?
            }
        };
        times.insert(local_time, Value::String(instant.to_string()));
    }
    fields.insert("statement_times".into(), Value::Object(times));
    Ok(())
}

fn apply_source_instance_snapshot(
    state: &ApiState,
    type_name: &str,
    fields: &mut Map<String, Value>,
) -> Result<Option<String>, HttpError> {
    let Some(binding) = state
        .registry
        .get(type_name)
        .and_then(|entry| entry.source_instance.as_ref())
    else {
        return Ok(None);
    };
    let Some(source_instance_id) = fields
        .get(&binding.id_field)
        .and_then(Value::as_str)
        .map(str::to_owned)
    else {
        return Ok(None);
    };
    let snapshot = resolve_source_instance(state, type_name, &source_instance_id)?;
    if type_name == "bank_statement_import" && !fields.contains_key("statement_timezone") {
        let source = &state.registry[&binding.type_name];
        let connection = rusqlite::Connection::open(
            state
                .storage_root
                .join(&source.resource_id)
                .join(&source.storage.path),
        )
        .map_err(storage_http_error)?;
        let timezone: Option<String> = connection
            .query_row(
                "SELECT statement_timezone FROM bank_source_instances WHERE uuid=?1",
                [&source_instance_id],
                |row| row.get(0),
            )
            .map_err(storage_http_error)?;
        let timezone = timezone
            .or_else(|| {
                (snapshot.get("provider_id").and_then(Value::as_str) == Some("icard"))
                    .then(|| "Europe/Sofia".to_owned())
            })
            .ok_or_else(|| {
                HttpError::new(
                    StatusCode::UNPROCESSABLE_ENTITY,
                    "statement_timezone_required",
                    "Set a statement time zone on the source or provide one for the file",
                )
            })?;
        fields.insert("statement_timezone".into(), Value::String(timezone));
    }
    for (field, value) in snapshot {
        if fields
            .get(&field)
            .is_some_and(|existing| existing != &value)
        {
            return Err(HttpError::new(
                StatusCode::UNPROCESSABLE_ENTITY,
                "source_instance_conflict",
                format!("Field {field} conflicts with the durable source instance"),
            ));
        }
        fields.insert(field, value);
    }
    Ok(Some(source_instance_id))
}

fn resolve_json_source_instances(state: &ApiState, payload: &mut Value) -> Result<(), HttpError> {
    let entities = match payload {
        Value::Object(_) => std::slice::from_mut(payload),
        Value::Array(entities) => entities.as_mut_slice(),
        _ => return Ok(()),
    };
    for entity in entities {
        let Some(fields) = entity.as_object_mut() else {
            continue;
        };
        let Some(type_name) = fields
            .get("type")
            .and_then(Value::as_str)
            .map(str::to_owned)
        else {
            continue;
        };
        apply_source_instance_snapshot(state, &type_name, fields)?;
        if type_name == "bank_source_instance" {
            if fields.get("statement_timezone").and_then(Value::as_str) == Some("") {
                fields.remove("statement_timezone");
            }
            if !fields.contains_key("statement_timezone")
                && fields.get("provider_id").and_then(Value::as_str) == Some("icard")
            {
                fields.insert(
                    "statement_timezone".into(),
                    Value::String("Europe/Sofia".into()),
                );
            }
            if let Some(zone) = fields.get("statement_timezone").and_then(Value::as_str) {
                jiff::tz::TimeZone::get(zone).map_err(|error| {
                    HttpError::new(
                        StatusCode::UNPROCESSABLE_ENTITY,
                        "invalid_statement_timezone",
                        error.to_string(),
                    )
                })?;
            }
        }
        if type_name == "bank_statement_import" {
            fields.remove("statement_times");
            if fields.contains_key("statement_timezone") {
                normalize_statement_times(fields).map_err(|message| {
                    HttpError::new(
                        StatusCode::UNPROCESSABLE_ENTITY,
                        "invalid_statement_time",
                        message,
                    )
                })?;
            }
        }
    }
    Ok(())
}

async fn processing_resume(
    State(state): State<ApiState>,
    Json(request): Json<ProcessingResumeRequest>,
) -> Result<(StatusCode, Json<Value>), HttpError> {
    if Uuid::parse_str(&request.job_id).is_err() {
        return Err(HttpError::new(
            StatusCode::BAD_REQUEST,
            "invalid_job_id",
            "jobId must be a UUID",
        ));
    }
    if request.revision.is_empty() {
        return Err(HttpError::new(
            StatusCode::BAD_REQUEST,
            "invalid_revision",
            "revision must not be empty",
        ));
    }
    let queue = state.queue.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Processing queue is not configured",
        )
    })?;
    let formats = state.formats.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Extraction registry is not configured",
        )
    })?;
    let semantics = state.semantics.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Semantic registry is not configured",
        )
    })?;
    let source_snapshot = if let Some(source_instance_id) = &request.source_instance_id {
        let envelope = queue
            .get_artifact(&request.job_id, "submission_envelope", "v1")
            .map_err(storage_http_error)?
            .ok_or_else(|| storage_http_error("submission envelope does not exist"))?;
        let type_name = envelope
            .get("type")
            .and_then(Value::as_str)
            .ok_or_else(|| storage_http_error("submission envelope type is invalid"))?;
        let mut fields = envelope
            .get("fields")
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        let binding = state
            .registry
            .get(type_name)
            .and_then(|entry| entry.source_instance.as_ref())
            .ok_or_else(|| storage_http_error("submission type lacks source binding"))?;
        fields.insert(
            binding.id_field.clone(),
            Value::String(source_instance_id.clone()),
        );
        apply_source_instance_snapshot(&state, type_name, &mut fields)?;
        fields.remove("type");
        Some(fields)
    } else {
        None
    };
    let resume_time = now_ms();
    queue
        .resume_attention(&request.job_id, &request.revision, resume_time)
        .map_err(|error| match error.code() {
            "not_found" => {
                HttpError::new(StatusCode::NOT_FOUND, "job_not_found", error.to_string())
            }
            "revision_conflict" => {
                HttpError::new(StatusCode::CONFLICT, "revision_conflict", error.to_string())
            }
            "not_actionable" | "invalid_transition" => HttpError::new(
                StatusCode::CONFLICT,
                "job_not_actionable",
                error.to_string(),
            ),
            _ => HttpError::new(
                StatusCode::INTERNAL_SERVER_ERROR,
                "storage_unavailable",
                error.to_string(),
            ),
        })?;
    if let Some(source) = source_snapshot {
        queue
            .put_artifact(
                &request.job_id,
                "resolution_input",
                "v1",
                &json!({
                    "sourceInstanceId": request.source_instance_id,
                    "fields": source,
                }),
                resume_time,
            )
            .map_err(storage_http_error)?;
    }
    let job = resume_form_job_with_contracts(
        &state.runtime,
        queue,
        formats,
        semantics,
        state.contracts.as_deref(),
        &request.job_id,
        MAX_FILE_BYTES,
        now_ms(),
    )
    .map_err(|error| {
        HttpError::new(StatusCode::UNPROCESSABLE_ENTITY, "processing_failed", error)
    })?;
    let (status, label) = match job.domain_stage {
        datapath_processing_core::DomainStage::Completed => (StatusCode::OK, "completed"),
        datapath_processing_core::DomainStage::NeedsInput => (StatusCode::ACCEPTED, "needs_input"),
        datapath_processing_core::DomainStage::NeedsAgent => (StatusCode::ACCEPTED, "needs_agent"),
        _ => (StatusCode::ACCEPTED, "processing"),
    };
    Ok((
        status,
        Json(json!({
            "status": label,
            "jobId": job.id,
            "stage": job.domain_stage,
        })),
    ))
}

async fn processing_uploads(
    State(state): State<ApiState>,
    Query(query): Query<ProcessingUploadsQuery>,
) -> Result<Json<Value>, HttpError> {
    let queue = state.queue.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Processing queue is not configured",
        )
    })?;
    let Some(job_id) = query.job_id else {
        return Ok(Json(
            json!({"items": queue.upload_summaries(&query.resource_id).map_err(storage_http_error)?}),
        ));
    };
    Uuid::parse_str(&job_id).map_err(|_| {
        HttpError::new(
            StatusCode::BAD_REQUEST,
            "invalid_job_id",
            "Processing job id must be a UUID",
        )
    })?;
    let job = queue
        .get(&job_id)
        .map_err(storage_http_error)?
        .filter(|job| job.resource_id == query.resource_id)
        .ok_or_else(|| {
            HttpError::new(
                StatusCode::NOT_FOUND,
                "processing_job_not_found",
                "Processing job does not exist",
            )
        })?;
    let dataset = queue
        .get_artifact(&job.id, "extracted_dataset", "v1")
        .map_err(storage_http_error)?
        .map(serde_json::from_value::<ExtractedDataset>)
        .transpose()
        .map_err(storage_http_error)?;
    let tables = dataset
        .into_iter()
        .flat_map(|dataset| dataset.tables)
        .take(10)
        .map(|table| {
            let columns: Vec<_> = table.columns.iter().take(30).collect();
            let mut locations = Vec::new();
            let rows: Vec<_> = table
                .rows
                .iter()
                .take(50)
                .map(|row| {
                    let cells: Vec<_> = columns
                        .iter()
                        .map(|column| row.cells.iter().find(|cell| cell.column_id == column.id))
                        .collect();
                    locations.push(
                        cells
                            .iter()
                            .map(|cell| {
                                cell.and_then(|cell| cell.evidence.first()).map(|evidence| {
                                    match evidence {
                                        datapath_data_contracts::Evidence::Spreadsheet {
                                            row,
                                            column,
                                            ..
                                        } => format!("Row {row}, column {column}"),
                                        datapath_data_contracts::Evidence::Pdf {
                                            page,
                                            bbox,
                                            ..
                                        } => format!("Page {page}, bounds {bbox:?}"),
                                    }
                                })
                            })
                            .collect::<Vec<_>>(),
                    );
                    cells
                        .into_iter()
                        .map(|cell| match cell.map(|cell| &cell.value) {
                            Some(Value::String(value)) => {
                                Value::String(value.chars().take(500).collect())
                            }
                            Some(value) if value.is_boolean() || value.is_number() => value.clone(),
                            _ => Value::Null,
                        })
                        .collect::<Vec<_>>()
                })
                .collect();
            json!({
                "name": table.name.unwrap_or(table.id),
                "columns": columns.iter().map(|column| &column.name).collect::<Vec<_>>(),
                "rows": rows,
                "locations": locations,
                "totalRows": table.rows.len(),
            })
        })
        .collect::<Vec<_>>();
    Ok(Json(json!({"tables":tables})))
}

async fn processing_context(
    State(state): State<ApiState>,
    Query(query): Query<ProcessingContextQuery>,
) -> Result<Json<Value>, HttpError> {
    Uuid::parse_str(&query.job_id).map_err(|_| {
        HttpError::new(
            StatusCode::BAD_REQUEST,
            "invalid_job_id",
            "Processing job id must be a UUID",
        )
    })?;
    let queue = state.queue.as_ref().ok_or_else(|| {
        HttpError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "processing_unavailable",
            "Processing queue is not configured",
        )
    })?;
    let job = queue
        .get(&query.job_id)
        .map_err(storage_http_error)?
        .ok_or_else(|| {
            HttpError::new(
                StatusCode::NOT_FOUND,
                "processing_job_not_found",
                "Processing job does not exist",
            )
        })?;
    if !matches!(
        job.domain_stage,
        datapath_processing_core::DomainStage::NeedsAgent
            | datapath_processing_core::DomainStage::NeedsInput
    ) {
        return Err(HttpError::new(
            StatusCode::CONFLICT,
            "processing_job_not_actionable",
            "Processing job no longer needs agent or user attention",
        ));
    }
    let revision = queue
        .attention_items()
        .map_err(storage_http_error)?
        .into_iter()
        .find(|item| item.job_id == job.id)
        .map(|item| item.revision)
        .ok_or_else(|| {
            HttpError::new(
                StatusCode::CONFLICT,
                "processing_job_not_actionable",
                "Processing job is not active",
            )
        })?;
    let artifact = |kind: &str| -> Result<Value, HttpError> {
        Ok(queue
            .get_artifact(&job.id, kind, "v1")
            .map_err(storage_http_error)?
            .map(|value| {
                if kind == "extracted_dataset" {
                    sanitize_extracted_dataset(value)
                } else {
                    sanitize_authoring_artifact(value)
                }
            })
            .unwrap_or(Value::Null))
    };
    Ok(Json(json!({
        "status": "ok",
        "job": {
            "jobId": job.id,
            "resourceId": job.resource_id,
            "mediaType": job.media_type,
            "sourceContext": job.source_context,
            "importContext": job.import_context,
            "stage": job.domain_stage,
            "revision": revision,
        },
        "artifacts": {
            "extractedDataset": artifact("extracted_dataset")?,
            "semanticResolution": artifact("semantic_resolution")?,
            "mappingResolution": artifact("mapping_resolution")?,
            "resolutionInput": artifact("resolution_input")?,
            "submissionEnvelope": artifact("submission_envelope")?,
        }
    })))
}

fn sanitize_authoring_artifact(value: Value) -> Value {
    match value {
        Value::Object(values) => Value::Object(
            values
                .into_iter()
                .filter(|(key, _)| {
                    !matches!(
                        key.as_str(),
                        "sha256" | "storedAs" | "fileName" | "original_name" | "relative_path"
                    )
                })
                .map(|(key, value)| (key, sanitize_authoring_artifact(value)))
                .collect(),
        ),
        Value::Array(values) => Value::Array(
            values
                .into_iter()
                .map(sanitize_authoring_artifact)
                .collect(),
        ),
        value => value,
    }
}

fn sanitize_extracted_dataset(value: Value) -> Value {
    match sanitize_authoring_artifact(value) {
        Value::Object(values) => Value::Object(
            values
                .into_iter()
                .filter(|(key, _)| !matches!(key.as_str(), "rows" | "cells"))
                .map(|(key, value)| (key, sanitize_extracted_dataset(value)))
                .collect(),
        ),
        Value::Array(values) => {
            Value::Array(values.into_iter().map(sanitize_extracted_dataset).collect())
        }
        value => value,
    }
}

#[cfg(test)]
mod authoring_projection_tests {
    use super::*;

    #[test]
    fn extracted_dataset_projection_omits_row_values_but_keeps_schema() {
        let projected = sanitize_extracted_dataset(json!({
            "tables": [{
                "name": "Transactions",
                "columns": [{"id": "c0", "name": "Owner"}],
                "rows": [{"cells": [{"column_id": "c0", "value": "Roman"}]}]
            }]
        }));

        assert!(projected["tables"][0]["columns"].is_array());
        assert_eq!(projected["tables"][0]["rows"], Value::Null);
        assert!(!projected.to_string().contains("Roman"));
    }
}

async fn forms(State(state): State<ApiState>, request: Request) -> Result<Response, HttpError> {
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
        let mut payload = serde_json::from_slice(&bytes).map_err(|error| {
            HttpError::new(StatusCode::BAD_REQUEST, "malformed_body", error.to_string())
        })?;
        resolve_json_source_instances(&state, &mut payload)?;
        return state
            .runtime
            .submit(payload)
            .map(|value| Json(value).into_response())
            .map_err(core_error);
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
            .map(|(status, value)| (status, Json(value)).into_response());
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
        "constraint_violation" => StatusCode::UNPROCESSABLE_ENTITY,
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

#[derive(Clone)]
struct PreparedPipeline {
    source: Option<(String, String)>,
    extraction: PipelineExtraction,
    resolution: SemanticResolution,
    publication: Value,
    fields: Map<String, Value>,
    contracts: Option<Arc<ContractPipelineRegistries>>,
}

fn contextual_mapping<'a>(
    resolution: &'a datapath_data_contracts::ContractMappingResolution,
    fields: &Map<String, Value>,
) -> Option<&'a datapath_data_contracts::ContractMapping> {
    if resolution.status == ContractMappingStatus::Matched {
        return resolution.selected.as_ref();
    }
    let source_instance_id = fields
        .get("source_instance_id")
        .and_then(Value::as_str)
        .filter(|value| Uuid::parse_str(value).is_ok());
    let provider_id = fields
        .get("provider_id")
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty());
    let subject_id = fields
        .get("subject_id")
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty());
    let candidate = (resolution.status == ContractMappingStatus::NeedsConfirmation
        && resolution.candidates.len() == 1
        && source_instance_id.is_some()
        && provider_id.is_some()
        && subject_id.is_some())
    .then(|| &resolution.candidates[0])?;
    candidate
        .diagnostics
        .iter()
        .all(|diagnostic| {
            matches!(
                diagnostic.code.as_str(),
                "SUBJECT_REQUIRED" | "PROVIDER_REQUIRED"
            )
        })
        .then_some(candidate)
}

impl DomainPipelineSteps for PreparedPipeline {
    fn extract(&self, _job: &Job) -> Result<PipelineExtraction, String> {
        Ok(self.extraction.clone())
    }

    fn match_source(&self, _dataset: &ExtractedDataset) -> Result<SemanticResolution, String> {
        Ok(self.resolution.clone())
    }

    fn map_validate_publish(
        &self,
        _dataset: &ExtractedDataset,
        selected: &SemanticCandidate,
    ) -> Result<PipelinePublication, String> {
        if let Some(registries) = &self.contracts {
            let resolution = registries
                .mappings
                .resolve_source(&selected.id, &selected.version);
            let mapping = contextual_mapping(&resolution, &self.fields);
            if mapping.is_none() {
                let status = match resolution.status {
                    ContractMappingStatus::NoMatch => "no_match",
                    ContractMappingStatus::NeedsConfirmation => "needs_confirmation",
                    ContractMappingStatus::Ambiguous => "ambiguous",
                    ContractMappingStatus::Matched => unreachable!(),
                };
                return Ok(PipelinePublication::NeedsInput(json!({
                    "status": status,
                    "sourceFormat": {"id": selected.id, "version": selected.version},
                    "candidates": resolution.candidates,
                })));
            }
            return registries
                .publish_active_mapping(
                    mapping.expect("mapping is selected"),
                    &self.publication,
                    self.source
                        .as_ref()
                        .map(|(hash, name)| (hash.as_str(), name.as_str())),
                )
                .map(PipelinePublication::Published);
        }
        Ok(PipelinePublication::Published(self.publication.clone()))
    }
}

struct PendingPipeline {
    job_id: String,
    extraction: PipelineExtraction,
    resolution: SemanticResolution,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct SubmissionEnvelope {
    version: u32,
    #[serde(rename = "type")]
    type_name: String,
    file_field: String,
    fields: Map<String, Value>,
    source: Value,
}

struct ResumeFormSteps<'a> {
    import_id: Uuid,
    source: (&'a str, &'a str),
    extraction: PipelineExtraction,
    resolution: SemanticResolution,
    runtime: &'a FormRuntime,
    envelope: SubmissionEnvelope,
    records: Vec<Value>,
    contracts: Option<&'a ContractPipelineRegistries>,
}

impl DomainPipelineSteps for ResumeFormSteps<'_> {
    fn extract(&self, _job: &Job) -> Result<PipelineExtraction, String> {
        Ok(self.extraction.clone())
    }

    fn match_source(&self, _dataset: &ExtractedDataset) -> Result<SemanticResolution, String> {
        Ok(self.resolution.clone())
    }

    fn map_validate_publish(
        &self,
        _dataset: &ExtractedDataset,
        selected: &SemanticCandidate,
    ) -> Result<PipelinePublication, String> {
        if let Some(registries) = self.contracts {
            let resolution = registries
                .mappings
                .resolve_source(&selected.id, &selected.version);
            let mapping = contextual_mapping(&resolution, &self.envelope.fields);
            if mapping.is_none() {
                let status = match resolution.status {
                    ContractMappingStatus::NoMatch => "no_match",
                    ContractMappingStatus::NeedsConfirmation => "needs_confirmation",
                    ContractMappingStatus::Ambiguous => "ambiguous",
                    ContractMappingStatus::Matched => unreachable!(),
                };
                return Ok(PipelinePublication::NeedsInput(json!({
                    "status": status,
                    "sourceFormat": {"id": selected.id, "version": selected.version},
                    "candidates": resolution.candidates,
                })));
            }
            let mapping = mapping.expect("mapping is selected");
            let mut fields = self.envelope.fields.clone();
            fields.insert(
                "type".into(),
                Value::String(self.envelope.type_name.clone()),
            );
            fields.insert(
                self.envelope.file_field.clone(),
                Value::Array(self.records.clone()),
            );
            if self.envelope.type_name == "bank_statement_import"
                && fields.contains_key("statement_timezone")
            {
                normalize_statement_times(&mut fields)?;
            }
            let submission = self
                .runtime
                .submit_for_job(Value::Object(fields), self.import_id)
                .map_err(|error| error.to_string())?;
            return registries
                .publish_active_mapping(mapping, &submission, Some(self.source))
                .map(PipelinePublication::Published);
        }
        let mut fields = self.envelope.fields.clone();
        fields.insert(
            "type".into(),
            Value::String(self.envelope.type_name.clone()),
        );
        fields.insert(
            self.envelope.file_field.clone(),
            Value::Array(self.records.clone()),
        );
        self.runtime
            .submit_for_job(Value::Object(fields), self.import_id)
            .map(PipelinePublication::Published)
            .map_err(|error| error.to_string())
    }
}

pub fn resume_form_job(
    runtime: &FormRuntime,
    queue: &FileQueue,
    formats: &FormatRegistry,
    semantics: &SemanticRegistry,
    job_id: &str,
    max_bytes: usize,
    now_ms: i64,
) -> Result<Job, String> {
    resume_form_job_with_contracts(
        runtime, queue, formats, semantics, None, job_id, max_bytes, now_ms,
    )
}

#[allow(clippy::too_many_arguments)]
pub fn resume_form_job_with_contracts(
    runtime: &FormRuntime,
    queue: &FileQueue,
    formats: &FormatRegistry,
    semantics: &SemanticRegistry,
    contracts: Option<&ContractPipelineRegistries>,
    job_id: &str,
    max_bytes: usize,
    now_ms: i64,
) -> Result<Job, String> {
    let job = queue
        .get(job_id)
        .map_err(|error| error.to_string())?
        .ok_or_else(|| "processing job does not exist".to_owned())?;
    let envelope = queue
        .get_artifact(job_id, "submission_envelope", "v1")
        .map_err(|error| error.to_string())?
        .ok_or_else(|| "submission envelope does not exist".to_owned())?;
    let mut envelope: SubmissionEnvelope =
        serde_json::from_value(envelope).map_err(|error| error.to_string())?;
    if envelope.version != 1 || !envelope.source.is_object() {
        return Err("submission envelope is invalid".into());
    }
    if let Some(input) = queue
        .get_artifact(job_id, "resolution_input", "v1")
        .map_err(|error| error.to_string())?
    {
        let fields = input
            .get("fields")
            .and_then(Value::as_object)
            .ok_or_else(|| "resolution input is invalid".to_owned())?;
        for (field, value) in fields {
            envelope.fields.insert(field.clone(), value.clone());
        }
    }
    let bytes = queue
        .read_job_bytes(&job)
        .map_err(|error| error.to_string())?;
    let descriptor = FileDescriptor {
        name: &job.original_name,
        media_type: &job.media_type,
    };
    let parsed = extract_file(&bytes, descriptor, max_bytes).map_err(|error| error.to_string())?;
    let mut extraction = pipeline_extraction_from_parsed(&bytes, descriptor, parsed.clone());
    let source_sha = job.sha256.as_str();
    let records = if let ParsedFile::Pdf(layout) = &parsed {
        let matched = formats.extract_layout(layout);
        let format = matched
            .resolution
            .selected
            .ok_or("PDF extraction format is not uniquely matched")?;
        let result = matched
            .extraction
            .ok_or("PDF extraction did not produce records")?;
        if result.status != "accepted" || result.records.is_empty() {
            return Err(
                "matched document failed extraction validation or produced no records".into(),
            );
        }
        extraction = project_pdf_records(extraction, &format.id, &result);
        pdf_records_with_provenance(result, source_sha, &format.id)
    } else {
        records_from_parsed(formats, &parsed, source_sha)?
    };
    let dataset = match &extraction {
        PipelineExtraction::Dataset { dataset }
        | PipelineExtraction::PdfDataset { dataset, .. }
        | PipelineExtraction::NeedsAgent { dataset, .. } => dataset,
    };
    let resolution = semantics.resolve(dataset);
    run_domain_pipeline(
        queue,
        job_id,
        &ResumeFormSteps {
            import_id: Uuid::parse_str(job_id).map_err(|error| error.to_string())?,
            source: (&job.sha256, &job.original_name),
            extraction,
            resolution,
            runtime,
            envelope,
            records,
            contracts,
        },
        now_ms,
    )
    .map_err(|error| error.to_string())
}

#[allow(clippy::too_many_arguments)]
pub fn run_form_worker_once(
    runtime: &FormRuntime,
    queue: &FileQueue,
    formats: &FormatRegistry,
    semantics: &SemanticRegistry,
    contracts: Option<&ContractPipelineRegistries>,
    worker: &str,
    now_ms: i64,
    lease_ms: i64,
    max_bytes: usize,
) -> Result<WorkerRun, String> {
    run_worker_once(queue, worker, now_ms, lease_ms, |job| {
        resume_form_job_with_contracts(
            runtime, queue, formats, semantics, contracts, &job.id, max_bytes, now_ms,
        )
        .map(|_| ())
        .map_err(WorkerFailure::terminal)
    })
    .map_err(|error| error.to_string())
}

fn records_from_parsed(
    formats: &FormatRegistry,
    parsed: &ParsedFile,
    source_file_sha256: &str,
) -> Result<Vec<Value>, String> {
    let mut records = Vec::new();
    match parsed {
        ParsedFile::Spreadsheet(tables) => {
            for (table_index, table) in tables.iter().enumerate() {
                let result = formats.extract_table(
                    &table.columns,
                    &TableInput {
                        physical_rows: table.rows.clone(),
                    },
                );
                if result.resolution.status == RegistryStatus::Matched {
                    let extraction = result.extraction.expect("matched format extracts");
                    if extraction.status != "accepted" {
                        return Err("matched table failed extraction validation".into());
                    }
                    let table_id = table
                        .name
                        .clone()
                        .filter(|value| !value.is_empty())
                        .unwrap_or_else(|| format!("table_{table_index}"));
                    records.extend(extraction.records.into_iter().enumerate().map(
                        |(record_index, record)| {
                            let physical_row_index = extraction
                                .trace
                                .groups
                                .get(record_index)
                                .and_then(|group| group.physical_rows.first())
                                .copied()
                                .unwrap_or(record_index);
                            with_record_provenance(
                                record,
                                source_file_sha256,
                                &table_id,
                                physical_row_index,
                            )
                        },
                    ));
                } else if result.resolution.status == RegistryStatus::AmbiguousFormat {
                    return Err("spreadsheet extraction format is ambiguous".into());
                }
            }
        }
        ParsedFile::Pdf(_) => return Err("PDF records require semantic projection".into()),
    }
    if records.is_empty() {
        return Err("matched file produced no records".into());
    }
    Ok(records)
}

fn pdf_records_with_provenance(
    extraction: datapath_extract::TableExtractionResult,
    source_sha: &str,
    format: &str,
) -> Vec<Value> {
    extraction
        .records
        .into_iter()
        .enumerate()
        .map(|(index, record)| {
            let physical_row = extraction
                .trace
                .groups
                .get(index)
                .and_then(|group| group.physical_rows.first())
                .copied()
                .unwrap_or(index);
            with_record_provenance(record, source_sha, format, physical_row)
        })
        .collect()
}

fn with_record_provenance(
    mut record: Value,
    source_file_sha256: &str,
    source_table_id: &str,
    physical_row_index: usize,
) -> Value {
    if let Some(object) = record.as_object_mut() {
        object.insert(
            "_datapath".into(),
            json!({
                "sourceFileSha256": source_file_sha256,
                "sourceTableId": source_table_id,
                "physicalRowIndex": physical_row_index,
            }),
        );
    }
    record
}

fn semantic_resolution(
    status: RegistryStatus,
    selected: Option<datapath_extract::FormatMatch>,
    candidates: Vec<datapath_extract::FormatMatch>,
) -> SemanticResolution {
    let candidate = |candidate: datapath_extract::FormatMatch| SemanticCandidate {
        id: candidate.id,
        version: candidate.version,
        table_roles: BTreeMap::new(),
    };
    let status = match status {
        RegistryStatus::Matched => SemanticStatus::Matched,
        RegistryStatus::UnknownFormat => SemanticStatus::NoMatch,
        RegistryStatus::AmbiguousFormat => SemanticStatus::Ambiguous,
    };
    SemanticResolution {
        status,
        selected: selected.map(candidate),
        candidates: candidates.into_iter().map(candidate).collect(),
        diagnostics: Vec::<SemanticDiagnostic>::new(),
    }
}

fn resolved_pipeline_semantics(
    state: &ApiState,
    extraction: &PipelineExtraction,
    fallback: SemanticResolution,
) -> SemanticResolution {
    let Some(registry) = &state.semantics else {
        return fallback;
    };
    let dataset = match extraction {
        PipelineExtraction::Dataset { dataset }
        | PipelineExtraction::PdfDataset { dataset, .. }
        | PipelineExtraction::NeedsAgent { dataset, .. } => dataset,
    };
    registry.resolve(dataset)
}

async fn handle_multipart(
    state: &ApiState,
    content_type: &str,
    bytes: Bytes,
) -> Result<(StatusCode, Value), HttpError> {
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
    let type_name = fields
        .get("type")
        .and_then(Value::as_str)
        .map(str::to_owned)
        .ok_or_else(|| {
            HttpError::new(
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_entity",
                "Form entity requires a string type",
            )
        })?;
    let resource_id = state.resources.get(&type_name).cloned().ok_or_else(|| {
        HttpError::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "unknown_type",
            format!("Unknown form type: {type_name}"),
        )
    })?;
    if type_name == "bank_statement_import" {
        if uploads.len() > 1 {
            return Err(HttpError::new(
                StatusCode::BAD_REQUEST,
                "multiple_statement_files",
                "Upload one bank statement per request",
            ));
        }
        fields.remove("statement_times");
        if fields.get("statement_timezone").and_then(Value::as_str) == Some("") {
            fields.remove("statement_timezone");
        }
    }
    let explicit_timezone = fields
        .get("statement_timezone")
        .and_then(Value::as_str)
        .map(str::to_owned);
    let resolved_source_instance_id =
        apply_source_instance_snapshot(state, &type_name, &mut fields)?;
    let mut processing_source_context = resource_id.clone();
    if let Some(source_instance_id) = &resolved_source_instance_id {
        processing_source_context = format!("{resource_id}:source-instance:{source_instance_id}");
    }

    let mut prepared_files = Vec::new();
    let mut pending_pipelines = Vec::<PendingPipeline>::new();
    let mut tables_by_field = HashMap::<String, Vec<Value>>::new();
    let upload_count = uploads.len();
    let mut cached_jobs = 0usize;
    let mut cached_publication = None::<Value>;
    for upload in uploads {
        let lower_name = upload.file_name.to_ascii_lowercase();
        let delimited = delimited_extension(FileDescriptor {
            name: &upload.file_name,
            media_type: &upload.media_type,
        })
        .map_err(|error| {
            HttpError::new(StatusCode::BAD_REQUEST, error.code(), error.to_string())
        })?;
        let extension = if let Some(extension) = delimited {
            extension
        } else if lower_name.ends_with(".xlsx") {
            "xlsx"
        } else if lower_name.ends_with(".xls") {
            "xls"
        } else if lower_name.ends_with(".pdf") {
            "pdf"
        } else {
            return Err(HttpError::new(
                StatusCode::BAD_REQUEST,
                "unsupported_input",
                format!("No parser is available for file: {}", upload.file_name),
            ));
        };
        let mut stored_name = format!("{}.{extension}", Uuid::new_v4());
        let import_context = format!("{type_name}:{}", upload.field_name);
        let processing_job = match &state.queue {
            Some(queue) => {
                let completed = resolved_source_instance_id
                    .as_deref()
                    .map(|source_instance_id| {
                        queue.find_completed_for_source_instance(
                            &resource_id,
                            &import_context,
                            &upload.contents,
                            source_instance_id,
                        )
                    })
                    .transpose()
                    .map_err(|error| storage_http_error(error.to_string()))?
                    .flatten();
                Some(if let Some(completed) = completed {
                    completed
                } else {
                    queue
                        .adopt_bytes_in_context(
                            &resource_id,
                            &processing_source_context,
                            &import_context,
                            &upload.file_name,
                            &upload.media_type,
                            &upload.contents,
                            now_ms(),
                        )
                        .map_err(|error| storage_http_error(error.to_string()))?
                })
            }
            None => None,
        };
        if let Some(job) = &processing_job {
            stored_name = format!("{}.{extension}", job.id);
        }
        let stored_as = format!("uploads/{stored_name}");
        let source = json!({
            "fileName": upload.file_name,
            "storedAs": stored_as,
            "mediaType": upload.media_type,
        });
        if let (Some(queue), Some(job)) = (&state.queue, &processing_job) {
            if job.domain_stage == datapath_processing_core::DomainStage::Completed {
                let publication = queue
                    .get_artifact(&job.id, "publication_result", "v1")
                    .map_err(|error| storage_http_error(error.to_string()))?
                    .ok_or_else(|| {
                        storage_http_error("completed processing job has no publication result")
                    })?;
                if type_name == "bank_statement_import" {
                    if let Some(requested) = explicit_timezone.as_deref() {
                        let envelope = queue
                            .get_artifact(&job.id, "submission_envelope", "v1")
                            .map_err(storage_http_error)?;
                        let resolved = queue
                            .get_artifact(&job.id, "resolution_input", "v1")
                            .map_err(storage_http_error)?;
                        let previous = resolved
                            .as_ref()
                            .and_then(|item| item["fields"]["statement_timezone"].as_str())
                            .or_else(|| {
                                envelope
                                    .as_ref()
                                    .and_then(|item| item["fields"]["statement_timezone"].as_str())
                            })
                            .unwrap_or("Europe/Sofia");
                        if previous != requested {
                            return Err(HttpError::new(
                                StatusCode::CONFLICT, "statement_timezone_conflict",
                                "This file was already imported with a different statement time zone",
                            ));
                        }
                    }
                }
                if cached_publication
                    .as_ref()
                    .is_some_and(|cached| cached != &publication)
                {
                    return Err(storage_http_error(
                        "replayed files refer to different publication results",
                    ));
                }
                cached_publication = Some(publication);
                cached_jobs += 1;
                continue;
            }
            queue
                .put_artifact(
                    &job.id,
                    "submission_envelope",
                    "v1",
                    &json!({
                        "version": 1,
                        "type": type_name.clone(),
                        "fileField": upload.field_name,
                        "fields": fields,
                        "source": source,
                    }),
                    now_ms(),
                )
                .map_err(|error| storage_http_error(error.to_string()))?;
        }
        let parsed = extract_file(
            &upload.contents,
            FileDescriptor {
                name: &upload.file_name,
                media_type: &upload.media_type,
            },
            MAX_FILE_BYTES,
        )
        .map_err(|error| {
            HttpError::new(StatusCode::BAD_REQUEST, error.code(), error.to_string())
        })?;
        let pipeline_extraction = processing_job.as_ref().map(|_| {
            pipeline_extraction_from_parsed(
                &upload.contents,
                FileDescriptor {
                    name: &upload.file_name,
                    media_type: &upload.media_type,
                },
                parsed.clone(),
            )
        });
        let values = tables_by_field.entry(upload.field_name).or_default();
        match parsed {
            ParsedFile::Spreadsheet(tables) => {
                if let (Some(formats), Some(queue)) = (&state.formats, &state.queue) {
                    let mut extracted = Vec::new();
                    let mut unresolved = None;
                    for (table_index, table) in tables.iter().enumerate() {
                        let result = formats.extract_table(
                            &table.columns,
                            &TableInput {
                                physical_rows: table.rows.clone(),
                            },
                        );
                        if result.resolution.status != RegistryStatus::Matched {
                            if unresolved.is_none()
                                || result.resolution.status == RegistryStatus::AmbiguousFormat
                            {
                                unresolved = Some(result.resolution);
                            }
                            continue;
                        }
                        let extraction = result.extraction.expect("matched format extracts");
                        if extraction.status != "accepted" {
                            return Err(HttpError::new(
                                StatusCode::UNPROCESSABLE_ENTITY,
                                "extraction_rejected",
                                "Matched table failed extraction validation",
                            ));
                        }
                        let source_sha = processing_job
                            .as_ref()
                            .map(|job| job.sha256.as_str())
                            .unwrap_or_default();
                        let table_id = table
                            .name
                            .clone()
                            .filter(|value| !value.is_empty())
                            .unwrap_or_else(|| format!("table_{table_index}"));
                        extracted.extend(extraction.records.into_iter().enumerate().map(
                            |(record_index, record)| {
                                let physical_row_index = extraction
                                    .trace
                                    .groups
                                    .get(record_index)
                                    .and_then(|group| group.physical_rows.first())
                                    .copied()
                                    .unwrap_or(record_index);
                                with_record_provenance(
                                    record,
                                    source_sha,
                                    &table_id,
                                    physical_row_index,
                                )
                            },
                        ));
                    }
                    let must_queue = extracted.is_empty()
                        || unresolved.as_ref().is_some_and(|resolution| {
                            resolution.status == RegistryStatus::AmbiguousFormat
                        });
                    if must_queue {
                        let unresolved = unresolved.expect("unmatched tables have a resolution");
                        let resolution = match unresolved.status {
                            RegistryStatus::UnknownFormat => "unknown_format",
                            RegistryStatus::AmbiguousFormat => "ambiguous_format",
                            RegistryStatus::Matched => unreachable!(),
                        };
                        let job = processing_job.as_ref().expect("processing job exists");
                        let normalized_tables = tables
                            .iter()
                            .map(|table| {
                                json!({
                                    "name": table.name,
                                    "columns": table.columns,
                                    "rows": table.rows,
                                })
                            })
                            .collect::<Vec<_>>();
                        let extraction = pipeline_extraction
                            .clone()
                            .expect("processing extraction exists");
                        let format_resolution = resolved_pipeline_semantics(
                            state,
                            &extraction,
                            semantic_resolution(
                                unresolved.status,
                                unresolved.selected,
                                unresolved.candidates.clone(),
                            ),
                        );
                        let job = run_domain_pipeline(
                            queue,
                            &job.id,
                            &PreparedPipeline {
                                source: None,
                                extraction,
                                resolution: format_resolution,
                                publication: Value::Null,
                                fields: fields.clone(),
                                contracts: state.contracts.clone(),
                            },
                            now_ms(),
                        )
                        .map_err(|error| storage_http_error(error.to_string()))?;
                        let job = queue
                            .record_analysis(
                                &job.id,
                                &json!({
                                    "resolution": resolution,
                                    "tables": normalized_tables,
                                    "candidates": unresolved.candidates,
                                }),
                                now_ms(),
                            )
                            .map_err(|error| storage_http_error(error.to_string()))?;
                        return Ok((
                            StatusCode::ACCEPTED,
                            json!({
                                "status": "queued",
                                "resolution": resolution,
                                "jobId": job.id,
                                "sha256": job.sha256,
                                "candidates": job.analysis.as_ref()
                                    .and_then(|value| value.get("candidates"))
                                    .cloned()
                                    .unwrap_or_else(|| json!([])),
                            }),
                        ));
                    }
                    values.extend(extracted);
                    let matched = formats
                        .extract_table(
                            &tables[0].columns,
                            &TableInput {
                                physical_rows: tables[0].rows.clone(),
                            },
                        )
                        .resolution;
                    pending_pipelines.push(PendingPipeline {
                        job_id: processing_job
                            .as_ref()
                            .expect("processing job exists")
                            .id
                            .clone(),
                        extraction: pipeline_extraction
                            .clone()
                            .expect("processing extraction exists"),
                        resolution: resolved_pipeline_semantics(
                            state,
                            pipeline_extraction
                                .as_ref()
                                .expect("processing extraction exists"),
                            semantic_resolution(
                                matched.status,
                                matched.selected,
                                matched.candidates,
                            ),
                        ),
                    });
                } else {
                    values.extend(tables.into_iter().map(|table| {
                        let mut table = json!({
                            "name": table.name.unwrap_or_default(),
                            "columns": table.columns,
                            "rows": table.rows,
                        });
                        table
                            .as_object_mut()
                            .expect("table is an object")
                            .insert("source".into(), source.clone());
                        table
                    }));
                }
            }
            ParsedFile::Pdf(layout) => {
                if let (Some(formats), Some(queue)) = (&state.formats, &state.queue) {
                    let matched = formats.extract_layout(&layout);
                    if matched.resolution.status != RegistryStatus::Matched {
                        let job = processing_job.as_ref().expect("processing job exists");
                        let resolution = match matched.resolution.status {
                            RegistryStatus::UnknownFormat => "unknown_format",
                            RegistryStatus::AmbiguousFormat => "ambiguous_format",
                            RegistryStatus::Matched => unreachable!(),
                        };
                        let candidates = matched.resolution.candidates;
                        let extraction = pipeline_extraction
                            .clone()
                            .expect("processing extraction exists");
                        let format_resolution = resolved_pipeline_semantics(
                            state,
                            &extraction,
                            semantic_resolution(
                                matched.resolution.status,
                                matched.resolution.selected,
                                candidates.clone(),
                            ),
                        );
                        let job = run_domain_pipeline(
                            queue,
                            &job.id,
                            &PreparedPipeline {
                                source: None,
                                extraction,
                                resolution: format_resolution,
                                publication: Value::Null,
                                fields: fields.clone(),
                                contracts: state.contracts.clone(),
                            },
                            now_ms(),
                        )
                        .map_err(|error| storage_http_error(error.to_string()))?;
                        let job = queue
                            .record_analysis(
                                &job.id,
                                &json!({
                                    "resolution": resolution,
                                    "layout": layout,
                                    "candidates": candidates,
                                }),
                                now_ms(),
                            )
                            .map_err(|error| storage_http_error(error.to_string()))?;
                        return Ok((
                            StatusCode::ACCEPTED,
                            json!({
                                "status": "queued",
                                "resolution": resolution,
                                "jobId": job.id,
                                "sha256": job.sha256,
                                "candidates": job.analysis
                                    .as_ref()
                                    .and_then(|value| value.get("candidates"))
                                    .cloned()
                                    .unwrap_or_else(|| json!([])),
                            }),
                        ));
                    }
                    let extraction = matched.extraction.expect("matched format extracts");
                    if extraction.status != "accepted" {
                        return Err(HttpError::new(
                            StatusCode::UNPROCESSABLE_ENTITY,
                            "extraction_rejected",
                            "Matched document failed extraction validation",
                        ));
                    }
                    let source_sha = processing_job
                        .as_ref()
                        .map(|job| job.sha256.as_str())
                        .unwrap_or_default();
                    let candidate = project_pdf_records(
                        pipeline_extraction.expect("processing extraction exists"),
                        &matched
                            .resolution
                            .selected
                            .as_ref()
                            .expect("matched format")
                            .id,
                        &extraction,
                    );
                    values.extend(pdf_records_with_provenance(
                        extraction,
                        source_sha,
                        &matched
                            .resolution
                            .selected
                            .as_ref()
                            .expect("matched format")
                            .id,
                    ));
                    pending_pipelines.push(PendingPipeline {
                        job_id: processing_job
                            .as_ref()
                            .expect("processing job exists")
                            .id
                            .clone(),
                        extraction: candidate.clone(),
                        resolution: resolved_pipeline_semantics(
                            state,
                            &candidate,
                            semantic_resolution(
                                matched.resolution.status,
                                matched.resolution.selected,
                                matched.resolution.candidates,
                            ),
                        ),
                    });
                } else {
                    values.push(json!({"layout": layout, "source": source}));
                }
            }
        }
        prepared_files.push((stored_name, upload.contents));
    }
    for (field_name, tables) in tables_by_field {
        fields.insert(field_name, Value::Array(tables));
    }

    if cached_jobs == upload_count && upload_count > 0 {
        return Ok((
            StatusCode::OK,
            cached_publication.expect("cached upload has a publication result"),
        ));
    }
    if cached_jobs > 0 {
        return Err(HttpError::new(
            StatusCode::CONFLICT,
            "mixed_replay",
            "A multipart request cannot mix completed replayed files with new files",
        ));
    }

    if type_name == "bank_statement_import" && fields.contains_key("statement_timezone") {
        normalize_statement_times(&mut fields).map_err(|message| {
            HttpError::new(
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_statement_time",
                message,
            )
        })?;
    }
    let payload = Value::Object(fields.clone());
    let result = if upload_count == 1 && pending_pipelines.len() == 1 {
        let id = Uuid::parse_str(&pending_pipelines[0].job_id).map_err(storage_http_error)?;
        state.runtime.submit_for_job(payload, id)
    } else {
        state.runtime.submit(payload)
    }
    .map_err(core_error)?;
    if let Some(queue) = &state.queue {
        for pending in pending_pipelines {
            let source = queue
                .get(&pending.job_id)
                .map_err(|error| storage_http_error(error.to_string()))?
                .map(|job| (job.sha256, job.original_name));
            run_domain_pipeline(
                queue,
                &pending.job_id,
                &PreparedPipeline {
                    source,
                    extraction: pending.extraction,
                    resolution: pending.resolution,
                    publication: result.clone(),
                    fields: fields.clone(),
                    contracts: state.contracts.clone(),
                },
                now_ms(),
            )
            .map_err(|error| storage_http_error(error.to_string()))?;
        }
    }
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
    Ok((StatusCode::OK, result))
}

fn now_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as i64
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

#[cfg(test)]
mod statement_timezone_tests {
    use super::*;

    #[test]
    fn captures_timezone_and_normalizes_statement_times() {
        let mut fields = json!({
            "statement_timezone": "America/New_York",
            "tables": [{"occurredAt": "15.07.2026 12:34"}]
        })
        .as_object()
        .unwrap()
        .clone();
        normalize_statement_times(&mut fields).unwrap();
        assert_eq!(fields["statement_timezone"], "America/New_York");
        assert_eq!(
            fields["statement_times"]["15.07.2026 12:34"],
            "2026-07-15T16:34:00Z"
        );
        fields.insert("tables".into(), json!([{"occurredAt": "01.11.2026 01:30"}]));
        assert!(normalize_statement_times(&mut fields).is_err());
    }
}

#[cfg(test)]
mod generic_publication_tests {
    use super::*;

    #[test]
    fn publishes_valid_inventory_and_keeps_snapshot_after_rejection() {
        let root = tempfile::tempdir().unwrap();
        let resource = root.path().join("inventory");
        std::fs::create_dir(&resource).unwrap();
        let db = rusqlite::Connection::open(resource.join("inventory.sqlite")).unwrap();
        db.execute_batch(
            "CREATE TABLE raw(id TEXT, quantity INTEGER);
            INSERT INTO raw VALUES ('one', 5), ('bad', -1);
            CREATE VIEW inventory_stage AS SELECT id, quantity FROM raw;",
        )
        .unwrap();
        let mapping: datapath_data_contracts::ContractMapping = serde_json::from_value(json!({
            "resourceId":"inventory","id":"stock","version":"1","status":"active",
            "sourceFormat":{"id":"stock_csv","version":"1"},"targetContract":{"id":"inventory","version":"v1"},
            "view":"inventory_stage","confidence":1,"fields":[],"assumptions":[],"diagnostics":[]
        })).unwrap();
        let path = root.path().join("assertions.json");
        std::fs::write(
            &path,
            json!({"version":1,"sets":[{"resourceId":"inventory","id":"inventory_stage",
            "declaration":{"version":1,"dialect":"sqlite","view":"inventory_stage","assertions":[
                {"id":"has_quantity","type":"non_null","column":"quantity"}]}}]})
            .to_string(),
        )
        .unwrap();
        let mut pipeline = ContractPipelineRegistries::new(
            ContractMappingRegistry::from_value(json!({"version":1,"mappings":[]})).unwrap(),
            StableContractRegistry::from_value(json!({"version":1,"contracts":
                (["v1", "v2"].map(|version| json!({"id":"inventory","version":version,
                    "schema":{"type":"object","required":["quantity"],
                        "properties":{"quantity":{"type":"integer","minimum":0}}}})))
            }))
            .unwrap(),
            load_contract_assertion_registry(&path).unwrap(),
        );
        pipeline.storage_root = Some(root.path().to_owned());
        pipeline
            .storage_paths
            .insert("inventory".into(), "inventory.sqlite".into());
        for _ in 0..2 {
            let result = pipeline
                .publish_active_mapping(&mapping, &json!({"uuid":"one"}), None)
                .unwrap();
            assert_eq!(result["validatedRows"], 1);
        }
        assert!(pipeline
            .publish_active_mapping(&mapping, &json!({"uuid":"bad"}), None)
            .is_err());
        let mut v2 = mapping.clone();
        v2.target_contract.version = "v2".into();
        db.execute("UPDATE raw SET quantity=8 WHERE id='one'", [])
            .unwrap();
        pipeline
            .publish_active_mapping(&v2, &json!({"uuid":"one"}), None)
            .unwrap();
        db.execute("UPDATE raw SET quantity=-1 WHERE id='one'", [])
            .unwrap();
        assert!(pipeline
            .publish_active_mapping(&mapping, &json!({"uuid":"one"}), None)
            .is_err());
        let rows = db
            .prepare(
                "SELECT contract_version, json_extract(payload_json,'$.quantity')
             FROM published_contract_rows ORDER BY contract_version",
            )
            .unwrap()
            .query_map([], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, i64>(1)?))
            })
            .unwrap()
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        assert_eq!(rows, [("v1".to_owned(), 5), ("v2".to_owned(), 8)]);
    }
}
