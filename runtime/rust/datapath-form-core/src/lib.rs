use std::collections::{BTreeSet, HashMap, HashSet};
use std::fmt;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use chrono::{SecondsFormat, Utc};
use jsonschema::Validator;
use rusqlite::types::Value as SqlValue;
use rusqlite::{params_from_iter, Connection, OptionalExtension};
use serde::de::{Error as DeError, MapAccess, Visitor};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Value;
use thiserror::Error;
use uuid::Uuid;

#[derive(Clone, Debug)]
pub struct DataTypeDefinition {
    pub type_name: String,
    pub table: String,
    pub resource_id: String,
    pub storage_path: String,
    pub schema: Value,
}

#[derive(Clone, Debug)]
pub struct StorageViewDefinition {
    pub resource_id: String,
    pub storage_path: String,
    pub name: String,
    pub query: String,
}

pub type DataTypeRegistry = HashMap<String, RegistryDataType>;

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RegistryDataType {
    #[serde(rename = "type")]
    pub type_name: String,
    pub table: String,
    pub resource_id: String,
    pub storage: RegistryStorage,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub source_instance: Option<RegistrySourceInstanceBinding>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub write_check: Option<String>,
    pub schema: Value,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct RegistrySourceInstanceBinding {
    #[serde(rename = "type")]
    pub type_name: String,
    pub id_field: String,
    pub snapshot_fields: HashMap<String, String>,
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
pub enum RegistryBuildError {
    #[error("registry key {key} does not match type {type_name}")]
    RegistryKeyMismatch { key: String, type_name: String },
    #[error("unsupported storage driver: {0}")]
    UnsupportedDriver(String),
    #[error("invalid source instance binding for {type_name}: {message}")]
    InvalidSourceInstanceBinding { type_name: String, message: String },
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

struct UniqueRegistry(DataTypeRegistry);

impl<'de> Deserialize<'de> for UniqueRegistry {
    fn deserialize<D>(deserializer: D) -> Result<Self, D::Error>
    where
        D: Deserializer<'de>,
    {
        struct RegistryVisitor;

        impl<'de> Visitor<'de> for RegistryVisitor {
            type Value = UniqueRegistry;

            fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
                formatter.write_str("a compiled data type registry")
            }

            fn visit_map<A>(self, mut map: A) -> Result<Self::Value, A::Error>
            where
                A: MapAccess<'de>,
            {
                let mut registry = HashMap::new();
                while let Some((key, value)) = map.next_entry::<String, RegistryDataType>()? {
                    if registry.insert(key.clone(), value).is_some() {
                        return Err(A::Error::custom(format!(
                            "duplicate data type registry key: {key}"
                        )));
                    }
                }
                Ok(UniqueRegistry(registry))
            }
        }

        deserializer.deserialize_map(RegistryVisitor)
    }
}

pub fn parse_registry(bytes: &[u8]) -> Result<DataTypeRegistry, RegistryLoadError> {
    Ok(serde_json::from_slice::<UniqueRegistry>(bytes)?.0)
}

pub fn load_registry(path: impl AsRef<Path>) -> Result<DataTypeRegistry, RegistryLoadError> {
    parse_registry(&fs::read(path)?)
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct FormError {
    code: &'static str,
    index: Option<usize>,
    message: String,
}

impl FormError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            index: None,
            message: message.into(),
        }
    }

    fn at(mut self, index: usize) -> Self {
        self.index = Some(index);
        self
    }

    pub fn code(&self) -> &'static str {
        self.code
    }

    pub fn index(&self) -> Option<usize> {
        self.index
    }
}

#[derive(Clone, Debug, Eq, Hash, PartialEq)]
struct StorageKey {
    resource_id: String,
    path: String,
}

#[derive(Clone, Debug)]
struct Column {
    name: String,
    sql_type: &'static str,
    required: bool,
}

struct PreparedDataType {
    table: String,
    storage: StorageKey,
    columns: Vec<Column>,
    validator: Validator,
    write_check: Option<String>,
}

pub struct FormRuntime {
    definitions: HashMap<String, PreparedDataType>,
    storage: Mutex<HashMap<StorageKey, Connection>>,
}

impl fmt::Debug for FormRuntime {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("FormRuntime")
            .field("data_types", &self.definitions.keys().collect::<Vec<_>>())
            .finish_non_exhaustive()
    }
}

impl FormRuntime {
    pub fn from_registry(
        storage_root: impl AsRef<Path>,
        registry: DataTypeRegistry,
    ) -> Result<Self, RegistryBuildError> {
        for entry in registry.values() {
            let Some(binding) = &entry.source_instance else {
                continue;
            };
            let source = registry.get(&binding.type_name).ok_or_else(|| {
                RegistryBuildError::InvalidSourceInstanceBinding {
                    type_name: entry.type_name.clone(),
                    message: format!("unknown data type {}", binding.type_name),
                }
            })?;
            if source.resource_id != entry.resource_id
                || source.storage.driver != entry.storage.driver
                || source.storage.path != entry.storage.path
            {
                return Err(RegistryBuildError::InvalidSourceInstanceBinding {
                    type_name: entry.type_name.clone(),
                    message: "source and import must share resource SQLite storage".into(),
                });
            }
            let import_properties = entry
                .schema
                .get("properties")
                .and_then(Value::as_object)
                .ok_or_else(|| RegistryBuildError::InvalidSourceInstanceBinding {
                    type_name: entry.type_name.clone(),
                    message: "import schema has no properties".into(),
                })?;
            let source_properties = source
                .schema
                .get("properties")
                .and_then(Value::as_object)
                .ok_or_else(|| RegistryBuildError::InvalidSourceInstanceBinding {
                    type_name: entry.type_name.clone(),
                    message: "source schema has no properties".into(),
                })?;
            if !import_properties.contains_key(&binding.id_field) {
                return Err(RegistryBuildError::InvalidSourceInstanceBinding {
                    type_name: entry.type_name.clone(),
                    message: format!("missing import id field {}", binding.id_field),
                });
            }
            for (target, source) in &binding.snapshot_fields {
                if !import_properties.contains_key(target)
                    || !source_properties.contains_key(source)
                {
                    return Err(RegistryBuildError::InvalidSourceInstanceBinding {
                        type_name: entry.type_name.clone(),
                        message: format!("invalid snapshot field {target} -> {source}"),
                    });
                }
            }
        }
        let mut definitions = Vec::with_capacity(registry.len());
        let mut views = Vec::new();
        let mut checks = Vec::new();
        for (key, entry) in registry {
            if key != entry.type_name {
                return Err(RegistryBuildError::RegistryKeyMismatch {
                    key,
                    type_name: entry.type_name,
                });
            }
            if entry.storage.driver != "sqlite" {
                return Err(RegistryBuildError::UnsupportedDriver(entry.storage.driver));
            }
            if let Some(check) = entry.write_check {
                validate_identifier(&check, "write check")?;
                if !entry.storage.views.iter().any(|view| view.name == check) {
                    return Err(FormError::new(
                        "invalid_resource",
                        format!("Write check {check} references an undeclared view"),
                    )
                    .into());
                }
                checks.push((entry.type_name.clone(), check));
            }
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
        let mut runtime = Self::new_with_views(storage_root, definitions, views)?;
        for (type_name, check) in checks {
            runtime
                .definitions
                .get_mut(&type_name)
                .expect("compiled type")
                .write_check = Some(check);
        }
        Ok(runtime)
    }

    pub fn new(
        storage_root: impl AsRef<Path>,
        definitions: Vec<DataTypeDefinition>,
    ) -> Result<Self, FormError> {
        Self::new_with_views(storage_root, definitions, Vec::new())
    }

    pub fn new_with_views(
        storage_root: impl AsRef<Path>,
        definitions: Vec<DataTypeDefinition>,
        views: Vec<StorageViewDefinition>,
    ) -> Result<Self, FormError> {
        let storage_root = storage_root.as_ref();
        fs::create_dir_all(storage_root).map_err(storage_error)?;
        let mut prepared = HashMap::new();
        let mut storage = HashMap::<StorageKey, Connection>::new();

        for view in &views {
            validate_identifier(&view.resource_id, "resource")?;
            validate_identifier(&view.name, "view")?;
        }

        for definition in definitions {
            validate_identifier(&definition.type_name, "data type")?;
            validate_identifier(&definition.table, "table")?;
            validate_identifier(&definition.resource_id, "resource")?;
            if prepared.contains_key(&definition.type_name) {
                return Err(FormError::new(
                    "invalid_resource",
                    format!("Duplicate data type: {}", definition.type_name),
                ));
            }
            let database_path = storage_path(
                storage_root,
                &definition.resource_id,
                &definition.storage_path,
            )?;
            let key = StorageKey {
                resource_id: definition.resource_id.clone(),
                path: definition.storage_path.clone(),
            };
            if !storage.contains_key(&key) {
                if let Some(parent) = database_path.parent() {
                    fs::create_dir_all(parent).map_err(storage_error)?;
                }
                let connection = Connection::open(&database_path).map_err(storage_error)?;
                for view in views.iter().filter(|view| {
                    view.resource_id == key.resource_id && view.storage_path == key.path
                }) {
                    connection
                        .execute_batch(&format!("DROP VIEW IF EXISTS \"{}\"", view.name))
                        .map_err(storage_error)?;
                }
                storage.insert(key.clone(), connection);
            }
            let columns = schema_columns(&definition.schema)?;
            ensure_table(
                storage.get(&key).expect("storage was inserted"),
                &definition.table,
                &columns,
            )?;
            let validator = jsonschema::validator_for(&definition.schema).map_err(|error| {
                FormError::new("invalid_resource", format!("Invalid JSON Schema: {error}"))
            })?;
            prepared.insert(
                definition.type_name,
                PreparedDataType {
                    table: definition.table,
                    storage: key,
                    columns,
                    validator,
                    write_check: None,
                },
            );
        }

        for view in views {
            let key = StorageKey {
                resource_id: view.resource_id,
                path: view.storage_path,
            };
            let connection = storage.get_mut(&key).ok_or_else(|| {
                FormError::new(
                    "invalid_resource",
                    format!("View {} references unknown storage", view.name),
                )
            })?;
            let transaction = connection.transaction().map_err(storage_error)?;
            transaction
                .execute_batch(&format!(
                    "DROP VIEW IF EXISTS \"{}\"; CREATE VIEW \"{}\" AS {}",
                    view.name, view.name, view.query
                ))
                .map_err(storage_error)?;
            transaction.commit().map_err(storage_error)?;
        }

        Ok(Self {
            definitions: prepared,
            storage: Mutex::new(storage),
        })
    }

    pub fn submit(&self, payload: Value) -> Result<Value, FormError> {
        self.submit_with_id(payload, None)
    }

    /// Persist a single submission under a durable, server-assigned identity.
    pub fn submit_for_job(&self, payload: Value, id: Uuid) -> Result<Value, FormError> {
        if !payload.is_object() {
            return Err(FormError::new(
                "invalid_entity",
                "A job requires one form object",
            ));
        }
        self.submit_with_id(payload, Some(id))
    }

    fn submit_with_id(&self, payload: Value, id: Option<Uuid>) -> Result<Value, FormError> {
        let is_batch = payload.is_array();
        let records = match payload {
            Value::Array(records) if records.is_empty() => {
                return Err(FormError::new(
                    "invalid_entity",
                    "Form payload array must not be empty",
                ));
            }
            Value::Array(records) => records,
            record @ Value::Object(_) => vec![record],
            _ => {
                return Err(FormError::new(
                    "invalid_entity",
                    "Form payload must be an object or non-empty array",
                ));
            }
        };

        let mut resolved = Vec::with_capacity(records.len());
        for (index, record) in records.iter().enumerate() {
            let object = record.as_object().ok_or_else(|| {
                FormError::new("invalid_entity", "Form entity must be an object").at(index)
            })?;
            let type_name = object.get("type").and_then(Value::as_str).ok_or_else(|| {
                FormError::new("invalid_entity", "Form entity requires a string type").at(index)
            })?;
            let definition = self.definitions.get(type_name).ok_or_else(|| {
                FormError::new("unknown_type", format!("Unknown form type: {type_name}")).at(index)
            })?;
            if let Err(error) = definition.validator.validate(record) {
                return Err(FormError::new("invalid_entity", error.to_string()).at(index));
            }
            resolved.push((record, definition));
        }

        let storage_key = resolved[0].1.storage.clone();
        if resolved
            .iter()
            .any(|(_, definition)| definition.storage != storage_key)
        {
            return Err(FormError::new(
                "incompatible_storage",
                "Form batch must use one storage transaction",
            ));
        }

        let mut stores = self
            .storage
            .lock()
            .map_err(|_| FormError::new("storage_unavailable", "Storage lock is unavailable"))?;
        let connection = stores
            .get_mut(&storage_key)
            .ok_or_else(|| FormError::new("storage_unavailable", "Storage is not initialized"))?;
        let transaction = connection.transaction().map_err(storage_error)?;
        let mut persisted = Vec::with_capacity(resolved.len());

        let checks = resolved
            .iter()
            .filter_map(|(_, definition)| definition.write_check.as_deref())
            .collect::<BTreeSet<_>>();

        let batch_created_at = Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true);
        for (record, definition) in resolved {
            let uuid = id.unwrap_or_else(Uuid::new_v4).to_string();
            insert_record(
                &transaction,
                &definition.table,
                &definition.columns,
                record,
                &uuid,
                &batch_created_at,
                id.is_some(),
            )?;
            let created_at = if id.is_some() {
                transaction
                    .query_row(
                        &format!(
                            "SELECT created_at FROM \"{}\" WHERE uuid = ?1",
                            definition.table
                        ),
                        [&uuid],
                        |row| row.get::<_, String>(0),
                    )
                    .map_err(storage_error)?
            } else {
                batch_created_at.clone()
            };
            let mut response = record.as_object().expect("validated object").clone();
            response.insert("uuid".into(), Value::String(uuid));
            response.insert("created_at".into(), Value::String(created_at));
            persisted.push(Value::Object(response));
        }
        for check in checks {
            let violation: Option<String> = transaction
                .query_row(
                    &format!("SELECT message FROM \"{check}\" ORDER BY message LIMIT 1"),
                    [],
                    |row| row.get(0),
                )
                .optional()
                .map_err(storage_error)?;
            if let Some(message) = violation {
                return Err(FormError::new("constraint_violation", message));
            }
        }
        transaction.commit().map_err(storage_error)?;

        if is_batch {
            Ok(Value::Array(persisted))
        } else {
            Ok(persisted.into_iter().next().expect("one record"))
        }
    }
}

fn validate_identifier(value: &str, label: &str) -> Result<(), FormError> {
    let mut characters = value.chars();
    let valid = characters
        .next()
        .is_some_and(|character| character == '_' || character.is_ascii_alphabetic())
        && characters.all(|character| character == '_' || character.is_ascii_alphanumeric());
    if valid {
        Ok(())
    } else {
        Err(FormError::new(
            "invalid_resource",
            format!("Invalid {label} identifier: {value}"),
        ))
    }
}

fn storage_path(root: &Path, resource_id: &str, relative: &str) -> Result<PathBuf, FormError> {
    let relative = Path::new(relative);
    if relative.as_os_str().is_empty()
        || relative.components().any(|component| {
            matches!(
                component,
                Component::ParentDir | Component::RootDir | Component::Prefix(_)
            )
        })
    {
        return Err(FormError::new(
            "invalid_resource",
            format!(
                "SQLite path escapes resource storage: {}",
                relative.display()
            ),
        ));
    }
    Ok(root.join(resource_id).join(relative))
}

fn schema_columns(schema: &Value) -> Result<Vec<Column>, FormError> {
    let properties = schema
        .get("properties")
        .and_then(Value::as_object)
        .ok_or_else(|| FormError::new("invalid_resource", "Schema requires object properties"))?;
    let required = schema
        .get("required")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect::<HashSet<_>>();
    let mut columns = Vec::new();
    for (name, property) in properties {
        if name == "type" {
            continue;
        }
        validate_identifier(name, "column")?;
        let (sql_type, nullable) = schema_sql_type(property)?;
        columns.push(Column {
            name: name.clone(),
            sql_type,
            required: required.contains(name.as_str()) && !nullable,
        });
    }
    Ok(columns)
}

fn schema_sql_type(property: &Value) -> Result<(&'static str, bool), FormError> {
    let types = match property.get("type") {
        Some(Value::String(value)) => vec![value.as_str()],
        Some(Value::Array(values)) => values.iter().filter_map(Value::as_str).collect(),
        _ if property.get("enum").is_some() || property.get("const").is_some() => vec!["string"],
        _ => {
            return Err(FormError::new(
                "invalid_resource",
                "Schema property requires a supported type",
            ));
        }
    };
    let nullable = types.contains(&"null");
    let sql_type = if types.contains(&"integer") || types.contains(&"boolean") {
        "INTEGER"
    } else if types.contains(&"number") {
        "REAL"
    } else {
        "TEXT"
    };
    Ok((sql_type, nullable))
}

fn ensure_table(connection: &Connection, table: &str, columns: &[Column]) -> Result<(), FormError> {
    let mut declarations = vec![
        "\"uuid\" TEXT PRIMARY KEY NOT NULL".to_owned(),
        "\"created_at\" TEXT NOT NULL".to_owned(),
    ];
    declarations.extend(columns.iter().map(|column| {
        format!(
            "\"{}\" {}{}",
            column.name,
            column.sql_type,
            if column.required { " NOT NULL" } else { "" }
        )
    }));
    connection
        .execute_batch(&format!(
            "CREATE TABLE IF NOT EXISTS \"{table}\" ({})",
            declarations.join(", ")
        ))
        .map_err(storage_error)?;

    let expected = std::iter::once("uuid")
        .chain(std::iter::once("created_at"))
        .chain(columns.iter().map(|column| column.name.as_str()))
        .collect::<HashSet<_>>();
    let existing = connection
        .prepare(&format!("PRAGMA table_info(\"{table}\")"))
        .map_err(storage_error)?
        .query_map([], |row| row.get::<_, String>(1))
        .map_err(storage_error)?
        .collect::<Result<Vec<_>, _>>()
        .map_err(storage_error)?;
    let existing_names = existing.iter().map(String::as_str).collect::<HashSet<_>>();
    for column in columns {
        if existing_names.contains(column.name.as_str()) {
            continue;
        }
        if column.required {
            return Err(FormError::new(
                "invalid_resource",
                format!(
                    "Cannot add required column {} to existing table {table}",
                    column.name
                ),
            ));
        }
        connection
            .execute_batch(&format!(
                "ALTER TABLE \"{table}\" ADD COLUMN \"{}\" {}",
                column.name, column.sql_type
            ))
            .map_err(storage_error)?;
    }
    for column in existing {
        if expected.contains(column.as_str()) {
            continue;
        }
        validate_identifier(&column, "stored column")?;
        connection
            .execute_batch(&format!("ALTER TABLE \"{table}\" DROP COLUMN \"{column}\""))
            .map_err(storage_error)?;
    }
    Ok(())
}

fn insert_record(
    transaction: &rusqlite::Transaction<'_>,
    table: &str,
    columns: &[Column],
    record: &Value,
    uuid: &str,
    created_at: &str,
    idempotent: bool,
) -> Result<(), FormError> {
    let object = record.as_object().expect("validated record is an object");
    let mut names = vec!["uuid".to_owned(), "created_at".to_owned()];
    names.extend(columns.iter().map(|column| column.name.clone()));
    let placeholders = (1..=names.len())
        .map(|index| format!("?{index}"))
        .collect::<Vec<_>>()
        .join(", ");
    let quoted_names = names
        .iter()
        .map(|name| format!("\"{name}\""))
        .collect::<Vec<_>>()
        .join(", ");
    let mut values = vec![
        SqlValue::Text(uuid.to_owned()),
        SqlValue::Text(created_at.to_owned()),
    ];
    values.extend(
        columns
            .iter()
            .map(|column| json_to_sql(object.get(&column.name))),
    );
    let conflict = if idempotent {
        " ON CONFLICT(uuid) DO NOTHING"
    } else {
        ""
    };
    transaction
        .execute(
            &format!("INSERT INTO \"{table}\" ({quoted_names}) VALUES ({placeholders}){conflict}"),
            params_from_iter(values),
        )
        .map(|_| ())
        .map_err(storage_error)
}

fn json_to_sql(value: Option<&Value>) -> SqlValue {
    match value {
        None | Some(Value::Null) => SqlValue::Null,
        Some(Value::Bool(value)) => SqlValue::Integer(i64::from(*value)),
        Some(Value::Number(value)) => value
            .as_i64()
            .map(SqlValue::Integer)
            .or_else(|| value.as_f64().map(SqlValue::Real))
            .unwrap_or(SqlValue::Null),
        Some(Value::String(value)) => SqlValue::Text(value.clone()),
        Some(value @ (Value::Array(_) | Value::Object(_))) => SqlValue::Text(value.to_string()),
    }
}

fn storage_error(error: impl fmt::Display) -> FormError {
    FormError::new("storage_unavailable", error.to_string())
}
