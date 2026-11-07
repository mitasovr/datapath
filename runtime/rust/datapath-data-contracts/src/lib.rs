use chrono::{DateTime, SecondsFormat, Utc};
use rusqlite::OptionalExtension;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashSet};
use std::fmt;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractedDataset {
    pub version: String,
    pub source: SourceFile,
    pub extractor: ExtractorIdentity,
    pub status: ExtractionStatus,
    pub tables: Vec<ExtractedTable>,
    pub quality: Quality,
    pub diagnostics: Vec<Diagnostic>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceFile {
    pub sha256: String,
    pub original_name: String,
    pub media_type: String,
    pub byte_size: u64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractorIdentity {
    pub id: String,
    pub version: String,
    pub providers: Vec<ProviderIdentity>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProviderIdentity {
    pub id: String,
    pub version: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExtractionStatus {
    Accepted,
    Rejected,
    AmbiguousFormat,
    LowQuality,
    InvalidOutput,
    ProviderFailure,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractedTable {
    pub id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    pub columns: Vec<ExtractedColumn>,
    pub rows: Vec<ExtractedRow>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractedColumn {
    pub id: String,
    pub index: u32,
    pub name: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractedRow {
    pub index: u64,
    pub cells: Vec<ExtractedCell>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractedCell {
    pub column_id: String,
    pub value: Value,
    pub evidence: Vec<Evidence>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Evidence {
    Pdf {
        page: u32,
        bbox: [f64; 4],
        observation_ids: Vec<String>,
    },
    Spreadsheet {
        sheet: String,
        row: u64,
        column: u64,
    },
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Quality {
    pub score: f64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Diagnostic {
    pub code: String,
    pub severity: DiagnosticSeverity,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiagnosticSeverity {
    Info,
    Warning,
    Error,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransactionV1 {
    pub contract: String,
    pub id: String,
    pub provenance: TransactionProvenance,
    pub subject_id: String,
    pub provider_id: String,
    pub occurred_at: String,
    pub value: f64,
    pub currency: String,
    pub unique_key: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_unique_key: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub transaction_type: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub merchant: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub account_hint: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub card_hint: Option<String>,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TransactionFingerprintInput<'a> {
    pub provider_id: &'a str,
    pub subject_id: &'a str,
    pub occurred_at: &'a str,
    pub value: f64,
    pub currency: &'a str,
    pub merchant: Option<&'a str>,
    pub description: Option<&'a str>,
    pub details: Option<&'a str>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct TransactionCandidate {
    pub source_batch_id: String,
    pub transaction: TransactionV1,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransactionFingerprintError {
    message: String,
}

impl fmt::Display for TransactionFingerprintError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for TransactionFingerprintError {}

pub fn transaction_fingerprint(
    input: &TransactionFingerprintInput<'_>,
    occurrence_ordinal: u32,
) -> Result<String, TransactionFingerprintError> {
    let provider = required_fingerprint_text(input.provider_id, "provider_id")?;
    let subject = required_fingerprint_text(input.subject_id, "subject_id")?;
    if occurrence_ordinal == 0 {
        return Err(fingerprint_error(
            "occurrence ordinal must be greater than zero",
        ));
    }
    if !input.value.is_finite() {
        return Err(fingerprint_error("transaction value must be finite"));
    }
    if input.currency.len() != 3 || !input.currency.bytes().all(|byte| byte.is_ascii_uppercase()) {
        return Err(fingerprint_error(
            "currency must be an uppercase ISO 4217 code",
        ));
    }
    let occurred_at = DateTime::parse_from_rfc3339(input.occurred_at)
        .map_err(|error| fingerprint_error(format!("occurred_at must be RFC 3339: {error}")))?
        .with_timezone(&Utc)
        .to_rfc3339_opts(SecondsFormat::AutoSi, true);
    let value = if input.value == 0.0 {
        "0".to_owned()
    } else {
        input.value.to_string()
    };
    let text_anchor = [input.merchant, input.description, input.details]
        .into_iter()
        .flatten()
        .map(normalize_fingerprint_text)
        .find(|value| !value.is_empty())
        .unwrap_or_default();
    let fields = [
        provider,
        subject,
        occurred_at,
        value,
        input.currency.to_owned(),
        text_anchor,
        occurrence_ordinal.to_string(),
    ];
    let mut canonical = String::from("transaction-fingerprint/v1");
    for field in fields {
        canonical.push('|');
        canonical.push_str(&field.len().to_string());
        canonical.push(':');
        canonical.push_str(&field);
    }
    Ok(format!(
        "txfp:v1:{:x}",
        Sha256::digest(canonical.as_bytes())
    ))
}

pub fn reconcile_transactions(
    candidates: Vec<TransactionCandidate>,
) -> Result<Vec<TransactionV1>, TransactionFingerprintError> {
    reconcile_transactions_with_type_anchor(candidates, |_| false)
}

/// Use transaction type in place of description for explicitly declared
/// projections of the same bank history.
pub fn reconcile_transactions_with_type_anchor(
    candidates: Vec<TransactionCandidate>,
    use_type: impl Fn(&TransactionV1) -> bool,
) -> Result<Vec<TransactionV1>, TransactionFingerprintError> {
    reconcile_transactions_with_sources(candidates, use_type, |_| {})
}

/// Report each accepted input row with its assigned canonical key.
pub fn reconcile_transactions_with_sources(
    candidates: Vec<TransactionCandidate>,
    use_type: impl Fn(&TransactionV1) -> bool,
    mut on_source: impl FnMut(&TransactionV1),
) -> Result<Vec<TransactionV1>, TransactionFingerprintError> {
    let projected = |row: &TransactionV1| {
        use_type(row)
            && row
                .transaction_type
                .as_deref()
                .is_some_and(|kind| !kind.trim().is_empty())
    };
    let fingerprint = |row: &TransactionV1, ordinal| {
        let mut input = fingerprint_input(row);
        if projected(row) {
            let anchor = format!(
                "transaction-type/v1:{}",
                row.transaction_type.as_deref().unwrap()
            );
            input.merchant = Some(&anchor);
            input.description = None;
            input.details = None;
            transaction_fingerprint(&input, ordinal)
        } else {
            transaction_fingerprint(&input, ordinal)
        }
    };
    let mut identifiers = BTreeMap::<String, std::collections::BTreeSet<String>>::new();
    for candidate in &candidates {
        let row = &candidate.transaction;
        if let Some(id) = row.source_unique_key.as_ref().filter(|_| projected(row)) {
            identifiers
                .entry(fingerprint(row, 1)?)
                .or_default()
                .insert(id.clone());
        }
    }
    let id_slot = |base: &str, row: &TransactionV1| {
        let id = row.source_unique_key.as_ref()?;
        let position = identifiers
            .get(base)?
            .iter()
            .position(|candidate| candidate == id)?;
        Some(position as u32 + 1)
    };
    let mut batches = BTreeMap::<String, Vec<TransactionV1>>::new();
    for candidate in candidates {
        let batch = candidate.source_batch_id.trim();
        if batch.is_empty() {
            return Err(fingerprint_error("source_batch_id must not be empty"));
        }
        batches
            .entry(batch.to_owned())
            .or_default()
            .push(candidate.transaction);
    }

    let mut reconciled = BTreeMap::<String, (ReconciliationOrder, TransactionV1)>::new();
    for transactions in batches.values_mut() {
        transactions.sort_by_key(source_order);
        let mut occurrences = BTreeMap::<String, u32>::new();
        let mut occupied = BTreeMap::<String, HashSet<u32>>::new();
        for row in transactions
            .iter()
            .filter(|row| projected(row) && row.source_unique_key.is_some())
        {
            let base = fingerprint(row, 1)?;
            if let Some(slot) = id_slot(&base, row) {
                occupied.entry(base).or_default().insert(slot);
            }
        }
        for mut transaction in transactions.drain(..) {
            let base = fingerprint(&transaction, 1)?;
            let ordinal = if let Some(slot) = id_slot(&base, &transaction) {
                slot
            } else {
                let used = occupied.entry(base.clone()).or_default();
                let ordinal = occurrences.entry(base).or_default();
                loop {
                    *ordinal += 1;
                    if used.insert(*ordinal) {
                        break *ordinal;
                    }
                }
            };
            let unique_key = fingerprint(&transaction, ordinal)?;
            transaction.unique_key = unique_key.clone();
            on_source(&transaction);
            let order = ReconciliationOrder {
                provider_id: transaction.provider_id.clone(),
                subject_id: transaction.subject_id.clone(),
                occurred_at: normalized_time(&transaction.occurred_at)?,
                text_anchor: transaction_text_anchor(&transaction),
                occurrence_ordinal: ordinal,
                unique_key: unique_key.clone(),
            };
            match reconciled.entry(unique_key) {
                std::collections::btree_map::Entry::Vacant(entry) => {
                    entry.insert((order, transaction));
                }
                std::collections::btree_map::Entry::Occupied(mut entry) => {
                    if representative_order(&transaction) < representative_order(&entry.get().1) {
                        entry.insert((order, transaction));
                    }
                }
            }
        }
    }
    let mut rows = reconciled.into_values().collect::<Vec<_>>();
    rows.sort_by(|left, right| left.0.cmp(&right.0));
    Ok(rows
        .into_iter()
        .map(|(_, transaction)| transaction)
        .collect())
}

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd)]
struct ReconciliationOrder {
    provider_id: String,
    subject_id: String,
    occurred_at: String,
    text_anchor: String,
    occurrence_ordinal: u32,
    unique_key: String,
}

fn fingerprint_input(transaction: &TransactionV1) -> TransactionFingerprintInput<'_> {
    TransactionFingerprintInput {
        provider_id: &transaction.provider_id,
        subject_id: &transaction.subject_id,
        occurred_at: &transaction.occurred_at,
        value: transaction.value,
        currency: &transaction.currency,
        merchant: transaction.merchant.as_deref(),
        description: transaction.description.as_deref(),
        details: transaction.details.as_deref(),
    }
}

fn normalized_time(value: &str) -> Result<String, TransactionFingerprintError> {
    DateTime::parse_from_rfc3339(value)
        .map_err(|error| fingerprint_error(format!("occurred_at must be RFC 3339: {error}")))
        .map(|value| {
            value
                .with_timezone(&Utc)
                .to_rfc3339_opts(SecondsFormat::AutoSi, true)
        })
}

fn transaction_text_anchor(transaction: &TransactionV1) -> String {
    [
        transaction.merchant.as_deref(),
        transaction.description.as_deref(),
        transaction.details.as_deref(),
    ]
    .into_iter()
    .flatten()
    .map(normalize_fingerprint_text)
    .find(|value| !value.is_empty())
    .unwrap_or_default()
}

fn source_order(transaction: &TransactionV1) -> (String, String, u64, String, String) {
    (
        transaction.provenance.source_file_sha256.clone(),
        transaction.provenance.source_table_id.clone(),
        transaction.provenance.source_row_index,
        transaction.provenance.source_format_id.clone(),
        transaction.id.clone(),
    )
}

fn representative_order(
    transaction: &TransactionV1,
) -> (bool, bool, String, String, String, u64, String) {
    (
        transaction.source_unique_key.is_none(),
        transaction
            .details
            .as_deref()
            .is_none_or(|details| details.trim().is_empty()),
        transaction.source_unique_key.clone().unwrap_or_default(),
        transaction.provenance.source_file_sha256.clone(),
        transaction.provenance.source_table_id.clone(),
        transaction.provenance.source_row_index,
        transaction.id.clone(),
    )
}

#[derive(Clone, Debug, PartialEq)]
pub struct MappingRevision {
    pub revision_id: String,
    pub source_format_id: String,
    pub source_format_version: String,
    pub declaration: Value,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ContractMapping {
    pub resource_id: String,
    pub id: String,
    pub version: String,
    status: ContractMappingLifecycle,
    pub source_format: ContractMappingIdentity,
    pub target_contract: ContractMappingIdentity,
    pub view: String,
    pub confidence: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reconciliation_anchor: Option<ReconciliationAnchor>,
    pub fields: Vec<ContractFieldMapping>,
    pub assumptions: Vec<String>,
    pub diagnostics: Vec<ContractMappingDiagnostic>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReconciliationAnchor {
    TransactionType,
}

impl ContractMapping {
    pub fn mapping_revision(&self) -> MappingRevision {
        MappingRevision {
            revision_id: format!("{}:{}:{}", self.resource_id, self.id, self.version),
            source_format_id: self.source_format.id.clone(),
            source_format_version: self.source_format.version.clone(),
            declaration: serde_json::to_value(self)
                .expect("ContractMapping serialization is infallible"),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ContractMappingIdentity {
    pub id: String,
    pub version: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ContractFieldMapping {
    pub target: String,
    pub sources: Vec<String>,
    pub expression: String,
    pub conversion: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ContractMappingDiagnostic {
    pub code: String,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum ContractMappingLifecycle {
    Proposal,
    NeedsConfirmation,
    Active,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct ContractMappingRegistryDeclaration {
    version: u32,
    mappings: Vec<ContractMapping>,
}

pub struct ContractMappingRegistry {
    mappings: Vec<ContractMapping>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ContractMappingStatus {
    NoMatch,
    Matched,
    NeedsConfirmation,
    Ambiguous,
}

#[derive(Clone, Debug, PartialEq)]
pub struct ContractMappingResolution {
    pub status: ContractMappingStatus,
    pub selected: Option<ContractMapping>,
    pub candidates: Vec<ContractMapping>,
}

impl ContractMappingRegistry {
    pub fn from_value(value: Value) -> Result<Self, Vec<String>> {
        let declaration = serde_json::from_value::<ContractMappingRegistryDeclaration>(value)
            .map_err(|error| vec![error.to_string()])?;
        let mut diagnostics = Vec::new();
        if declaration.version != 1 {
            diagnostics.push("Contract mapping registry version must be 1".into());
        }
        let mut identities = HashSet::new();
        for mapping in &declaration.mappings {
            if mapping.resource_id.is_empty()
                || mapping.id.is_empty()
                || mapping.version.is_empty()
                || mapping.source_format.id.is_empty()
                || mapping.source_format.version.is_empty()
                || mapping.target_contract.id.is_empty()
                || mapping.target_contract.version.is_empty()
                || mapping.view.is_empty()
                || !mapping.confidence.is_finite()
                || !(0.0..=1.0).contains(&mapping.confidence)
                || !identities.insert((
                    mapping.resource_id.clone(),
                    mapping.id.clone(),
                    mapping.version.clone(),
                ))
            {
                diagnostics.push(format!(
                    "Contract mapping {} has invalid identity",
                    mapping.id
                ));
            }
            let mut targets = HashSet::new();
            if mapping.fields.is_empty()
                || mapping.fields.iter().any(|field| {
                    field.target.is_empty()
                        || field.expression.is_empty()
                        || field.conversion.is_empty()
                        || field.sources.iter().any(String::is_empty)
                        || !targets.insert(field.target.clone())
                })
            {
                diagnostics.push(format!(
                    "Contract mapping {} has invalid fields",
                    mapping.id
                ));
            }
            if mapping.assumptions.iter().any(String::is_empty)
                || mapping
                    .diagnostics
                    .iter()
                    .any(|diagnostic| diagnostic.code.is_empty() || diagnostic.message.is_empty())
            {
                diagnostics.push(format!(
                    "Contract mapping {} has invalid audit data",
                    mapping.id
                ));
            }
            if mapping.status == ContractMappingLifecycle::Active && !mapping.diagnostics.is_empty()
            {
                diagnostics.push(format!(
                    "Active contract mapping {} cannot retain unresolved diagnostics",
                    mapping.id
                ));
            }
        }
        if diagnostics.is_empty() {
            Ok(Self {
                mappings: declaration.mappings,
            })
        } else {
            Err(diagnostics)
        }
    }

    pub fn resolve(
        &self,
        source_format_id: &str,
        source_format_version: &str,
        target_contract_id: &str,
        target_contract_version: &str,
    ) -> ContractMappingResolution {
        self.resolve_candidates(
            self.mappings
                .iter()
                .filter(|mapping| {
                    mapping.source_format.id == source_format_id
                        && mapping.source_format.version == source_format_version
                        && mapping.target_contract.id == target_contract_id
                        && mapping.target_contract.version == target_contract_version
                })
                .cloned()
                .collect(),
        )
    }

    pub fn publication_mapping(&self, revision: &str) -> Option<&ContractMapping> {
        self.mappings.iter().find(|mapping| {
            mapping.status != ContractMappingLifecycle::Proposal
                && mapping.mapping_revision().revision_id == revision
        })
    }

    pub fn uses_transaction_type_anchor(
        &self,
        resource_id: &str,
        provenance: &TransactionProvenance,
    ) -> bool {
        let mut matching = self.mappings.iter().filter(|mapping| {
            mapping.resource_id == resource_id
                && mapping.source_format.id == provenance.source_format_id
                && mapping.source_format.version == provenance.source_format_version
                && mapping.status != ContractMappingLifecycle::Proposal
        });
        let Some(mapping) = matching.next() else {
            return false;
        };
        matching.next().is_none()
            && mapping.reconciliation_anchor == Some(ReconciliationAnchor::TransactionType)
    }

    pub fn resolve_source(
        &self,
        source_format_id: &str,
        source_format_version: &str,
    ) -> ContractMappingResolution {
        self.resolve_candidates(
            self.mappings
                .iter()
                .filter(|mapping| {
                    mapping.source_format.id == source_format_id
                        && mapping.source_format.version == source_format_version
                })
                .cloned()
                .collect(),
        )
    }

    fn resolve_candidates(
        &self,
        mut candidates: Vec<ContractMapping>,
    ) -> ContractMappingResolution {
        candidates.sort_by(|left, right| {
            left.resource_id
                .cmp(&right.resource_id)
                .then_with(|| left.id.cmp(&right.id))
                .then_with(|| left.version.cmp(&right.version))
        });
        let active = candidates
            .iter()
            .filter(|mapping| mapping.status == ContractMappingLifecycle::Active)
            .cloned()
            .collect::<Vec<_>>();
        let status = if active.len() > 1 {
            ContractMappingStatus::Ambiguous
        } else if active.len() == 1 {
            ContractMappingStatus::Matched
        } else if candidates.is_empty() {
            ContractMappingStatus::NoMatch
        } else {
            ContractMappingStatus::NeedsConfirmation
        };
        ContractMappingResolution {
            selected: (status == ContractMappingStatus::Matched).then(|| active[0].clone()),
            status,
            candidates,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum MappingValidationStatus {
    Accepted,
    Rejected,
}

#[derive(Clone, Debug, PartialEq)]
pub struct MappingValidationResult {
    pub status: MappingValidationStatus,
    pub rows: Vec<Value>,
    pub diagnostics: Vec<String>,
}

#[derive(Debug)]
pub struct MappingValidationError {
    message: String,
}

impl fmt::Display for MappingValidationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for MappingValidationError {}

pub fn validate_contract_mapping_sqlite(
    connection: &rusqlite::Connection,
    mapping: &ContractMapping,
    contracts: &StableContractRegistry,
    assertions: &SqlAssertionSet,
) -> Result<MappingValidationResult, MappingValidationError> {
    let query = format!("SELECT * FROM {}", quote_identifier(&mapping.view));
    let mut statement = connection
        .prepare(&query)
        .map_err(mapping_validation_error)?;
    let columns = statement
        .column_names()
        .into_iter()
        .map(str::to_owned)
        .collect::<Vec<_>>();
    let mut query_rows = statement.query([]).map_err(mapping_validation_error)?;
    let mut rows = Vec::new();
    while let Some(row) = query_rows.next().map_err(mapping_validation_error)? {
        let mut object = serde_json::Map::new();
        for (index, column) in columns.iter().enumerate() {
            let value = match row.get_ref(index).map_err(mapping_validation_error)? {
                rusqlite::types::ValueRef::Null => Value::Null,
                rusqlite::types::ValueRef::Integer(value) => Value::from(value),
                rusqlite::types::ValueRef::Real(value) => serde_json::Number::from_f64(value)
                    .map(Value::Number)
                    .ok_or_else(|| mapping_validation_error("SQLite returned a non-finite real"))?,
                rusqlite::types::ValueRef::Text(value) => {
                    let text = std::str::from_utf8(value).map_err(mapping_validation_error)?;
                    if text.starts_with('{') || text.starts_with('[') {
                        serde_json::from_str(text).unwrap_or_else(|_| Value::String(text.into()))
                    } else {
                        Value::String(text.into())
                    }
                }
                rusqlite::types::ValueRef::Blob(_) => {
                    return Err(mapping_validation_error(
                        "Stable contract views cannot expose SQLite BLOB values",
                    ));
                }
            };
            object.insert(column.clone(), value);
        }
        rows.push(Value::Object(object));
    }
    drop(query_rows);
    drop(statement);
    let contract = contracts.validate_rows(
        &mapping.target_contract.id,
        &mapping.target_contract.version,
        &mapping.view,
        &rows,
    );
    let assertions = assertions
        .evaluate_sqlite(connection)
        .map_err(mapping_validation_error)?;
    let mut diagnostics = contract
        .diagnostics
        .into_iter()
        .map(|diagnostic| {
            format!(
                "{}:{}:{}",
                diagnostic.code, diagnostic.instance_path, diagnostic.message
            )
        })
        .collect::<Vec<_>>();
    diagnostics.extend(assertions.diagnostics.into_iter().map(|diagnostic| {
        format!(
            "{}:{}:{}",
            diagnostic.code, diagnostic.assertion_id, diagnostic.violation_count
        )
    }));
    let status = if contract.status == StableContractStatus::Accepted
        && assertions.status == SqlAssertionStatus::Accepted
    {
        MappingValidationStatus::Accepted
    } else {
        MappingValidationStatus::Rejected
    };
    Ok(MappingValidationResult {
        status,
        rows,
        diagnostics,
    })
}

fn mapping_validation_error(error: impl fmt::Display) -> MappingValidationError {
    MappingValidationError {
        message: error.to_string(),
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransactionPublicationResult {
    pub inserted_rows: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransactionPublicationError {
    code: &'static str,
    message: String,
}

pub fn ensure_transaction_publication_schema(
    connection: &rusqlite::Connection,
) -> Result<(), TransactionPublicationError> {
    connection
        .execute_batch(
            "CREATE TABLE IF NOT EXISTS mapping_revisions (
               revision_id TEXT PRIMARY KEY,
               source_format_id TEXT NOT NULL,
               source_format_version TEXT NOT NULL,
               declaration_json TEXT NOT NULL
             );
             CREATE TABLE IF NOT EXISTS published_transactions (
               provider_id TEXT NOT NULL,
               subject_id TEXT NOT NULL,
               unique_key TEXT NOT NULL,
               occurred_at TEXT NOT NULL,
               value REAL NOT NULL,
               currency TEXT NOT NULL,
               merchant TEXT,
               payload_json TEXT NOT NULL,
               PRIMARY KEY (provider_id, subject_id, unique_key)
             );
             CREATE TABLE IF NOT EXISTS transaction_publication_inputs (
               import_id TEXT PRIMARY KEY,
               rows_json TEXT NOT NULL
             );
             CREATE TABLE IF NOT EXISTS transaction_import_files (
               provider_id TEXT NOT NULL, subject_id TEXT NOT NULL,
               sha256 TEXT NOT NULL, filename TEXT NOT NULL,
               PRIMARY KEY (provider_id, subject_id, sha256)
             );
             CREATE TABLE IF NOT EXISTS transaction_publication_sources (
               provider_id TEXT NOT NULL, subject_id TEXT NOT NULL,
               unique_key TEXT NOT NULL, sha256 TEXT NOT NULL, format_id TEXT NOT NULL,
               PRIMARY KEY (provider_id, subject_id, unique_key, sha256, format_id)
             );",
        )
        .map_err(|error| publication_error("storage_failed", error.to_string()))
}

impl TransactionPublicationError {
    pub fn code(&self) -> &'static str {
        self.code
    }
}

impl fmt::Display for TransactionPublicationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for TransactionPublicationError {}

pub fn publish_transactions_sqlite(
    connection: &mut rusqlite::Connection,
    revision: &MappingRevision,
    rows: &[TransactionV1],
    contracts: &StableContractRegistry,
    assertions: &SqlAssertionSet,
) -> Result<TransactionPublicationResult, TransactionPublicationError> {
    let transaction = connection
        .transaction()
        .map_err(|error| publication_error("storage_failed", error.to_string()))?;
    let result = write_transactions_sqlite(&transaction, revision, rows, contracts, assertions)?;
    transaction
        .commit()
        .map_err(|error| publication_error("storage_failed", error.to_string()))?;
    Ok(result)
}

/// Replace the public snapshot inside the same transaction that read the candidate.
pub fn replace_transaction_snapshot_sqlite(
    transaction: &rusqlite::Transaction<'_>,
    revision: &MappingRevision,
    rows: &[TransactionV1],
    contracts: &StableContractRegistry,
    assertions: &SqlAssertionSet,
) -> Result<TransactionPublicationResult, TransactionPublicationError> {
    ensure_transaction_publication_schema(transaction)?;
    transaction
        .execute("DELETE FROM published_transactions", [])
        .map_err(|error| publication_error("storage_failed", error.to_string()))?;
    write_transactions_sqlite(transaction, revision, rows, contracts, assertions)
}

fn write_transactions_sqlite(
    transaction: &rusqlite::Transaction<'_>,
    revision: &MappingRevision,
    rows: &[TransactionV1],
    contracts: &StableContractRegistry,
    assertions: &SqlAssertionSet,
) -> Result<TransactionPublicationResult, TransactionPublicationError> {
    if revision.revision_id.trim().is_empty()
        || revision.source_format_id.trim().is_empty()
        || revision.source_format_version.trim().is_empty()
    {
        return Err(publication_error(
            "invalid_revision",
            "mapping revision identity must not be empty",
        ));
    }
    let row_values = rows
        .iter()
        .map(serde_json::to_value)
        .collect::<Result<Vec<_>, _>>()
        .map_err(|error| publication_error("serialization_failed", error.to_string()))?;
    let validation =
        contracts.validate_rows("transactions", "v1", "published_transactions", &row_values);
    if validation.status != StableContractStatus::Accepted {
        return Err(publication_error(
            "contract_failed",
            format!(
                "transaction contract rejected {} row(s)",
                validation.diagnostics.len()
            ),
        ));
    }
    let declaration = serde_json::to_string(&revision.declaration)
        .map_err(|error| publication_error("serialization_failed", error.to_string()))?;
    let existing_revision = transaction
        .query_row(
            "SELECT source_format_id, source_format_version, declaration_json
             FROM mapping_revisions WHERE revision_id = ?1",
            [&revision.revision_id],
            |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                ))
            },
        )
        .optional()
        .map_err(|error| publication_error("storage_failed", error.to_string()))?;
    match existing_revision {
        Some(existing)
            if existing
                != (
                    revision.source_format_id.clone(),
                    revision.source_format_version.clone(),
                    declaration.clone(),
                ) =>
        {
            return Err(publication_error(
                "publication_conflict",
                "mapping revision identity already contains different content",
            ));
        }
        Some(_) => {}
        None => {
            transaction
                .execute(
                    "INSERT INTO mapping_revisions
                     (revision_id, source_format_id, source_format_version, declaration_json)
                     VALUES (?1, ?2, ?3, ?4)",
                    rusqlite::params![
                        revision.revision_id,
                        revision.source_format_id,
                        revision.source_format_version,
                        declaration
                    ],
                )
                .map_err(|error| publication_error("storage_failed", error.to_string()))?;
        }
    }
    let mut inserted_rows = 0;
    for (row, payload) in rows.iter().zip(row_values) {
        let payload = serde_json::to_string(&payload)
            .map_err(|error| publication_error("serialization_failed", error.to_string()))?;
        let existing = transaction
            .query_row(
                "SELECT payload_json FROM published_transactions
                 WHERE provider_id = ?1 AND subject_id = ?2 AND unique_key = ?3",
                rusqlite::params![row.provider_id, row.subject_id, row.unique_key],
                |record| record.get::<_, String>(0),
            )
            .optional()
            .map_err(|error| publication_error("storage_failed", error.to_string()))?;
        if let Some(existing) = existing {
            if existing != payload {
                return Err(publication_error(
                    "publication_conflict",
                    format!(
                        "transaction {} already contains different content",
                        row.unique_key
                    ),
                ));
            }
            continue;
        }
        transaction
            .execute(
                "INSERT INTO published_transactions
                 (provider_id, subject_id, unique_key, occurred_at, value, currency, merchant, payload_json)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
                rusqlite::params![
                    row.provider_id,
                    row.subject_id,
                    row.unique_key,
                    row.occurred_at,
                    row.value,
                    row.currency,
                    row.merchant,
                    payload
                ],
            )
            .map_err(|error| publication_error("storage_failed", error.to_string()))?;
        inserted_rows += 1;
    }
    let assertion_result = assertions
        .evaluate_sqlite(transaction)
        .map_err(|error| publication_error("assertion_failed", error.to_string()))?;
    if assertion_result.status != SqlAssertionStatus::Accepted {
        return Err(publication_error(
            "assertion_failed",
            format!(
                "{} SQL assertion(s) failed",
                assertion_result.diagnostics.len()
            ),
        ));
    }
    Ok(TransactionPublicationResult { inserted_rows })
}

fn publication_error(
    code: &'static str,
    message: impl Into<String>,
) -> TransactionPublicationError {
    TransactionPublicationError {
        code,
        message: message.into(),
    }
}

fn required_fingerprint_text(
    value: &str,
    field: &str,
) -> Result<String, TransactionFingerprintError> {
    let value = value.trim();
    if value.is_empty() {
        Err(fingerprint_error(format!("{field} must not be empty")))
    } else {
        Ok(value.to_owned())
    }
}

fn normalize_fingerprint_text(value: &str) -> String {
    value
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase()
}

fn fingerprint_error(message: impl Into<String>) -> TransactionFingerprintError {
    TransactionFingerprintError {
        message: message.into(),
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransactionProvenance {
    pub source_file_sha256: String,
    pub source_format_id: String,
    pub source_format_version: String,
    pub source_table_id: String,
    pub source_row_index: u64,
}

pub const EXTRACTED_DATASET_V1_SCHEMA: &str =
    include_str!("../schemas/extracted-dataset-v1.schema.json");
pub const TRANSACTION_V1_SCHEMA: &str = include_str!("../schemas/transaction-v1.schema.json");

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SemanticStatus {
    NoMatch,
    Matched,
    Ambiguous,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SemanticDiagnostic {
    pub code: String,
    pub format_id: Option<String>,
    pub table_id: Option<String>,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SemanticCandidate {
    pub id: String,
    pub version: String,
    pub table_roles: BTreeMap<String, String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SemanticResolution {
    pub status: SemanticStatus,
    pub selected: Option<SemanticCandidate>,
    pub candidates: Vec<SemanticCandidate>,
    pub diagnostics: Vec<SemanticDiagnostic>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct SemanticRegistryDeclaration {
    version: u32,
    formats: Vec<SemanticFormatDeclaration>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct SemanticFormatDeclaration {
    id: String,
    version: String,
    tables: Vec<SemanticTableRoleDeclaration>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct SemanticTableRoleDeclaration {
    role: String,
    min: usize,
    max: usize,
    schema: Value,
}

struct CompiledTableRole {
    declaration: SemanticTableRoleDeclaration,
    validator: jsonschema::Validator,
}

struct CompiledSemanticFormat {
    id: String,
    version: String,
    roles: Vec<CompiledTableRole>,
}

pub struct SemanticRegistry {
    formats: Vec<CompiledSemanticFormat>,
}

impl SemanticRegistry {
    pub fn from_value(value: Value) -> Result<Self, Vec<SemanticDiagnostic>> {
        let declaration =
            serde_json::from_value::<SemanticRegistryDeclaration>(value).map_err(|error| {
                vec![SemanticDiagnostic {
                    code: "SEMANTIC_REGISTRY_INVALID".into(),
                    format_id: None,
                    table_id: None,
                    message: error.to_string(),
                }]
            })?;
        let mut diagnostics = Vec::new();
        if declaration.version != 1 {
            diagnostics.push(registry_diagnostic(
                "SEMANTIC_REGISTRY_INVALID",
                None,
                "Registry version must be 1.",
            ));
        }
        let mut identities = HashSet::new();
        let mut formats = Vec::new();
        for format in declaration.formats {
            if format.id.is_empty()
                || format.version.is_empty()
                || !identities.insert((format.id.clone(), format.version.clone()))
            {
                diagnostics.push(registry_diagnostic(
                    "SEMANTIC_FORMAT_DUPLICATE_OR_INVALID",
                    Some(&format.id),
                    "Format id/version must be non-empty and unique.",
                ));
                continue;
            }
            let mut role_names = HashSet::new();
            let mut roles = Vec::new();
            for role in format.tables {
                if role.role.is_empty()
                    || role.min > role.max
                    || !role_names.insert(role.role.clone())
                {
                    diagnostics.push(registry_diagnostic(
                        "SEMANTIC_ROLE_INVALID",
                        Some(&format.id),
                        "Role names must be unique and min must not exceed max.",
                    ));
                    continue;
                }
                match jsonschema::options()
                    .should_validate_formats(true)
                    .build(&role.schema)
                {
                    Ok(validator) => roles.push(CompiledTableRole {
                        declaration: role,
                        validator,
                    }),
                    Err(error) => diagnostics.push(registry_diagnostic(
                        "SEMANTIC_SCHEMA_INVALID",
                        Some(&format.id),
                        &error.to_string(),
                    )),
                }
            }
            formats.push(CompiledSemanticFormat {
                id: format.id,
                version: format.version,
                roles,
            });
        }
        if diagnostics.is_empty() {
            Ok(Self { formats })
        } else {
            Err(diagnostics)
        }
    }

    pub fn resolve(&self, dataset: &ExtractedDataset) -> SemanticResolution {
        let mut candidates = Vec::new();
        let mut diagnostics = Vec::new();
        for format in &self.formats {
            match match_format(format, dataset) {
                Ok(candidate) => candidates.push(candidate),
                Err(mut format_diagnostics) => diagnostics.append(&mut format_diagnostics),
            }
        }
        candidates.sort_by(|left, right| {
            left.id
                .cmp(&right.id)
                .then_with(|| left.version.cmp(&right.version))
        });
        let status = match candidates.len() {
            0 => SemanticStatus::NoMatch,
            1 => SemanticStatus::Matched,
            _ => SemanticStatus::Ambiguous,
        };
        let selected = (status == SemanticStatus::Matched).then(|| candidates[0].clone());
        SemanticResolution {
            status,
            selected,
            candidates,
            diagnostics,
        }
    }
}

fn registry_diagnostic(code: &str, format_id: Option<&str>, message: &str) -> SemanticDiagnostic {
    SemanticDiagnostic {
        code: code.into(),
        format_id: format_id.map(str::to_owned),
        table_id: None,
        message: message.into(),
    }
}

fn match_format(
    format: &CompiledSemanticFormat,
    dataset: &ExtractedDataset,
) -> Result<SemanticCandidate, Vec<SemanticDiagnostic>> {
    let mut role_candidates = Vec::new();
    let mut diagnostics = Vec::new();
    for table in &dataset.tables {
        let Some(value) = semantic_table_value(table) else {
            diagnostics.push(SemanticDiagnostic {
                code: "SEMANTIC_TABLE_SHAPE_INVALID".into(),
                format_id: Some(format.id.clone()),
                table_id: Some(table.id.clone()),
                message: "Cells must map exactly once to every declared column.".into(),
            });
            role_candidates.push(Vec::new());
            continue;
        };
        let matching = format
            .roles
            .iter()
            .enumerate()
            .filter_map(|(index, role)| role.validator.is_valid(&value).then_some(index))
            .collect::<Vec<_>>();
        if matching.is_empty() {
            diagnostics.push(SemanticDiagnostic {
                code: "SEMANTIC_TABLE_NO_ROLE".into(),
                format_id: Some(format.id.clone()),
                table_id: Some(table.id.clone()),
                message: "Table does not satisfy any declared role schema.".into(),
            });
        }
        role_candidates.push(matching);
    }
    let mut assignments = Vec::new();
    enumerate_assignments(
        0,
        &role_candidates,
        &mut vec![0; format.roles.len()],
        &mut Vec::new(),
        format,
        &mut assignments,
        2,
    );
    if assignments.len() != 1 {
        diagnostics.push(registry_diagnostic(
            if assignments.is_empty() {
                "SEMANTIC_FORMAT_NO_MATCH"
            } else {
                "SEMANTIC_FORMAT_AMBIGUOUS_ASSIGNMENT"
            },
            Some(&format.id),
            "Table roles do not have exactly one valid cardinality-respecting assignment.",
        ));
        return Err(diagnostics);
    }
    let assignment = assignments.pop().expect("one assignment");
    let table_roles = dataset
        .tables
        .iter()
        .zip(assignment)
        .map(|(table, role)| {
            (
                table.id.clone(),
                format.roles[role].declaration.role.clone(),
            )
        })
        .collect();
    Ok(SemanticCandidate {
        id: format.id.clone(),
        version: format.version.clone(),
        table_roles,
    })
}

fn enumerate_assignments(
    table_index: usize,
    candidates: &[Vec<usize>],
    counts: &mut [usize],
    current: &mut Vec<usize>,
    format: &CompiledSemanticFormat,
    assignments: &mut Vec<Vec<usize>>,
    limit: usize,
) {
    if assignments.len() >= limit {
        return;
    }
    if table_index == candidates.len() {
        if format
            .roles
            .iter()
            .enumerate()
            .all(|(index, role)| counts[index] >= role.declaration.min)
        {
            assignments.push(current.clone());
        }
        return;
    }
    for &role in &candidates[table_index] {
        if counts[role] >= format.roles[role].declaration.max {
            continue;
        }
        counts[role] += 1;
        current.push(role);
        enumerate_assignments(
            table_index + 1,
            candidates,
            counts,
            current,
            format,
            assignments,
            limit,
        );
        current.pop();
        counts[role] -= 1;
    }
}

fn semantic_table_value(table: &ExtractedTable) -> Option<Value> {
    let mut columns = table.columns.iter().collect::<Vec<_>>();
    columns.sort_by_key(|column| column.index);
    let column_ids = columns
        .iter()
        .map(|column| column.id.as_str())
        .collect::<HashSet<_>>();
    if column_ids.len() != columns.len() {
        return None;
    }
    let mut rows = Vec::new();
    for row in &table.rows {
        if row.cells.len() != columns.len() {
            return None;
        }
        let mut values = Vec::new();
        for column in &columns {
            let matches = row
                .cells
                .iter()
                .filter(|cell| cell.column_id == column.id)
                .collect::<Vec<_>>();
            if matches.len() != 1 {
                return None;
            }
            values.push(matches[0].value.clone());
        }
        rows.push(Value::Array(values));
    }
    Some(serde_json::json!({
        "name": table.name,
        "columns": columns.iter().map(|column| column.name.clone()).collect::<Vec<_>>(),
        "rows": rows,
    }))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StableContractStatus {
    Accepted,
    Rejected,
    UnknownContract,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StableContractDiagnostic {
    pub code: String,
    pub contract_id: String,
    pub contract_version: String,
    pub view: String,
    pub row_index: Option<usize>,
    pub instance_path: String,
    pub schema_path: String,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StableContractValidation {
    pub status: StableContractStatus,
    pub diagnostics: Vec<StableContractDiagnostic>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct StableContractRegistryDeclaration {
    version: u32,
    contracts: Vec<StableContractDeclaration>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct StableContractDeclaration {
    id: String,
    version: String,
    schema: Value,
}

struct CompiledStableContract {
    id: String,
    version: String,
    validator: jsonschema::Validator,
}

pub struct StableContractRegistry {
    contracts: Vec<CompiledStableContract>,
}

impl StableContractRegistry {
    pub fn from_value(value: Value) -> Result<Self, Vec<StableContractDiagnostic>> {
        let declaration = serde_json::from_value::<StableContractRegistryDeclaration>(value)
            .map_err(|error| {
                vec![contract_registry_diagnostic(
                    "STABLE_CONTRACT_REGISTRY_INVALID",
                    "",
                    "",
                    &error.to_string(),
                )]
            })?;
        if declaration.version != 1 {
            return Err(vec![contract_registry_diagnostic(
                "STABLE_CONTRACT_REGISTRY_INVALID",
                "",
                "",
                "Registry version must be 1.",
            )]);
        }
        let mut identities = HashSet::new();
        let mut contracts = Vec::new();
        let mut diagnostics = Vec::new();
        for contract in declaration.contracts {
            if contract.id.is_empty()
                || contract.version.is_empty()
                || !identities.insert((contract.id.clone(), contract.version.clone()))
            {
                diagnostics.push(contract_registry_diagnostic(
                    "STABLE_CONTRACT_DUPLICATE_OR_INVALID",
                    &contract.id,
                    &contract.version,
                    "Contract id/version must be non-empty and unique.",
                ));
                continue;
            }
            match jsonschema::options()
                .should_validate_formats(true)
                .build(&contract.schema)
            {
                Ok(validator) => contracts.push(CompiledStableContract {
                    id: contract.id,
                    version: contract.version,
                    validator,
                }),
                Err(error) => diagnostics.push(contract_registry_diagnostic(
                    "STABLE_CONTRACT_SCHEMA_INVALID",
                    &contract.id,
                    &contract.version,
                    &error.to_string(),
                )),
            }
        }
        if diagnostics.is_empty() {
            Ok(Self { contracts })
        } else {
            Err(diagnostics)
        }
    }

    pub fn validate_rows(
        &self,
        contract_id: &str,
        contract_version: &str,
        view: &str,
        rows: &[Value],
    ) -> StableContractValidation {
        let Some(contract) = self
            .contracts
            .iter()
            .find(|contract| contract.id == contract_id && contract.version == contract_version)
        else {
            return StableContractValidation {
                status: StableContractStatus::UnknownContract,
                diagnostics: vec![StableContractDiagnostic {
                    code: "STABLE_CONTRACT_UNKNOWN".into(),
                    contract_id: contract_id.into(),
                    contract_version: contract_version.into(),
                    view: view.into(),
                    row_index: None,
                    instance_path: String::new(),
                    schema_path: String::new(),
                    message: "Stable contract is not registered.".into(),
                }],
            };
        };
        let mut diagnostics = rows
            .iter()
            .enumerate()
            .flat_map(|(row_index, row)| {
                contract
                    .validator
                    .iter_errors(row)
                    .map(move |error| StableContractDiagnostic {
                        code: "STABLE_CONTRACT_ROW_INVALID".into(),
                        contract_id: contract_id.into(),
                        contract_version: contract_version.into(),
                        view: view.into(),
                        row_index: Some(row_index),
                        instance_path: error.instance_path().to_string(),
                        schema_path: error.schema_path().to_string(),
                        message: error.to_string(),
                    })
            })
            .collect::<Vec<_>>();
        diagnostics.sort_by(|left, right| {
            left.row_index
                .cmp(&right.row_index)
                .then_with(|| left.instance_path.cmp(&right.instance_path))
                .then_with(|| left.schema_path.cmp(&right.schema_path))
                .then_with(|| left.message.cmp(&right.message))
        });
        StableContractValidation {
            status: if diagnostics.is_empty() {
                StableContractStatus::Accepted
            } else {
                StableContractStatus::Rejected
            },
            diagnostics,
        }
    }
}

fn contract_registry_diagnostic(
    code: &str,
    contract_id: &str,
    contract_version: &str,
    message: &str,
) -> StableContractDiagnostic {
    StableContractDiagnostic {
        code: code.into(),
        contract_id: contract_id.into(),
        contract_version: contract_version.into(),
        view: String::new(),
        row_index: None,
        instance_path: String::new(),
        schema_path: String::new(),
        message: message.into(),
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SqlAssertionStatus {
    Accepted,
    Rejected,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SqlAssertionDiagnostic {
    pub code: String,
    pub view: String,
    pub assertion_id: String,
    pub violation_count: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SqlAssertionResult {
    pub status: SqlAssertionStatus,
    pub diagnostics: Vec<SqlAssertionDiagnostic>,
}

#[derive(Debug)]
pub struct SqlAssertionError {
    message: String,
}

impl std::fmt::Display for SqlAssertionError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for SqlAssertionError {}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct SqlAssertionSetDeclaration {
    version: u32,
    dialect: String,
    view: String,
    assertions: Vec<SqlAssertionDeclaration>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum SqlAssertionDeclaration {
    NonNull {
        id: String,
        column: String,
    },
    Unique {
        id: String,
        columns: Vec<String>,
        #[serde(default)]
        scope: Vec<String>,
    },
}

pub struct SqlAssertionSet {
    view: String,
    assertions: Vec<SqlAssertionDeclaration>,
}

impl SqlAssertionSet {
    pub fn view(&self) -> &str {
        &self.view
    }

    pub fn from_value(value: Value) -> Result<Self, SqlAssertionError> {
        let declaration = serde_json::from_value::<SqlAssertionSetDeclaration>(value)
            .map_err(sql_assertion_error)?;
        if declaration.version != 1 {
            return Err(sql_assertion_error("Assertion set version must be 1."));
        }
        if declaration.dialect != "sqlite" {
            return Err(sql_assertion_error(
                "Only the explicitly declared sqlite capability is supported.",
            ));
        }
        validate_sql_identifier(&declaration.view)?;
        let mut ids = HashSet::new();
        for assertion in &declaration.assertions {
            match assertion {
                SqlAssertionDeclaration::NonNull { id, column } => {
                    validate_assertion_id(id, &mut ids)?;
                    validate_sql_identifier(column)?;
                }
                SqlAssertionDeclaration::Unique { id, columns, scope } => {
                    validate_assertion_id(id, &mut ids)?;
                    if columns.is_empty() {
                        return Err(sql_assertion_error(
                            "Unique assertion requires at least one column.",
                        ));
                    }
                    let mut names = HashSet::new();
                    for column in scope.iter().chain(columns) {
                        validate_sql_identifier(column)?;
                        if !names.insert(column) {
                            return Err(sql_assertion_error(
                                "Unique assertion columns and scope must not repeat.",
                            ));
                        }
                    }
                }
            }
        }
        Ok(Self {
            view: declaration.view,
            assertions: declaration.assertions,
        })
    }

    pub fn evaluate_sqlite(
        &self,
        connection: &rusqlite::Connection,
    ) -> Result<SqlAssertionResult, SqlAssertionError> {
        let mut diagnostics = Vec::new();
        for assertion in &self.assertions {
            let (id, query) = match assertion {
                SqlAssertionDeclaration::NonNull { id, column } => (
                    id,
                    format!(
                        "SELECT COUNT(*) FROM {} WHERE {} IS NULL OR TRIM(CAST({} AS TEXT)) = ''",
                        quote_identifier(&self.view),
                        quote_identifier(column),
                        quote_identifier(column),
                    ),
                ),
                SqlAssertionDeclaration::Unique { id, columns, scope } => {
                    let group = scope
                        .iter()
                        .chain(columns)
                        .map(|column| quote_identifier(column))
                        .collect::<Vec<_>>()
                        .join(", ");
                    (
                        id,
                        format!(
                            "SELECT COUNT(*) FROM (SELECT 1 FROM {} GROUP BY {} HAVING COUNT(*) > 1)",
                            quote_identifier(&self.view),
                            group,
                        ),
                    )
                }
            };
            let violation_count = connection
                .query_row(&query, [], |row| row.get::<_, u64>(0))
                .map_err(sql_assertion_error)?;
            if violation_count > 0 {
                diagnostics.push(SqlAssertionDiagnostic {
                    code: match assertion {
                        SqlAssertionDeclaration::NonNull { .. } => "SQL_ASSERTION_NON_NULL_FAILED",
                        SqlAssertionDeclaration::Unique { .. } => "SQL_ASSERTION_UNIQUE_FAILED",
                    }
                    .into(),
                    view: self.view.clone(),
                    assertion_id: id.clone(),
                    violation_count,
                });
            }
        }
        Ok(SqlAssertionResult {
            status: if diagnostics.is_empty() {
                SqlAssertionStatus::Accepted
            } else {
                SqlAssertionStatus::Rejected
            },
            diagnostics,
        })
    }
}

fn validate_assertion_id(id: &str, ids: &mut HashSet<String>) -> Result<(), SqlAssertionError> {
    validate_sql_identifier(id)?;
    if !ids.insert(id.to_owned()) {
        return Err(sql_assertion_error("Assertion ids must be unique."));
    }
    Ok(())
}

fn validate_sql_identifier(value: &str) -> Result<(), SqlAssertionError> {
    let mut chars = value.chars();
    if !chars
        .next()
        .is_some_and(|character| character.is_ascii_alphabetic() || character == '_')
        || !chars.all(|character| character.is_ascii_alphanumeric() || character == '_')
    {
        return Err(sql_assertion_error(format!(
            "Invalid SQL identifier: {value}"
        )));
    }
    Ok(())
}

fn quote_identifier(value: &str) -> String {
    format!("\"{value}\"")
}

fn sql_assertion_error(error: impl std::fmt::Display) -> SqlAssertionError {
    SqlAssertionError {
        message: error.to_string(),
    }
}
