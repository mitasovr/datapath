use std::borrow::Cow;
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fmt;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use chrono::{SecondsFormat, Utc};
use jsonschema::Validator;
use rusqlite::types::Value as SqlValue;
use rusqlite::{params_from_iter, Connection, OpenFlags, OptionalExtension};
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

pub type DataTypeRegistry = HashMap<String, RegistryDataType>;

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct RegistryDataType {
    #[serde(rename = "type")]
    pub type_name: String,
    pub table: String,
    pub resource_id: String,
    pub storage: RegistryStorage,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub write_check: Option<String>,
    pub schema: Value,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct RegistryStorage {
    pub driver: String,
    pub path: String,
}

#[derive(Debug, Error)]
pub enum RegistryBuildError {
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
    candidates: Vec<String>,
}

impl FormError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            index: None,
            message: message.into(),
            candidates: Vec::new(),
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

    pub fn candidates(&self) -> &[String] {
        &self.candidates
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
    declares_type: bool,
    write_check: Option<WriteCheck>,
}

#[derive(Eq, Ord, PartialEq, PartialOrd)]
struct WriteCheck {
    view: String,
    scoped: bool,
}

impl PreparedDataType {
    fn validation_record<'a>(&self, record: &'a Value, type_name: &str) -> Cow<'a, Value> {
        if self.declares_type == record.get("type").is_some() {
            return Cow::Borrowed(record);
        }
        let mut object = record.as_object().expect("form object").clone();
        if self.declares_type {
            object.insert("type".into(), Value::String(type_name.to_owned()));
        } else {
            object.remove("type");
        }
        Cow::Owned(Value::Object(object))
    }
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
        let mut definitions = Vec::with_capacity(registry.len());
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
                checks.push((entry.type_name.clone(), check));
            }
            definitions.push(DataTypeDefinition {
                type_name: entry.type_name,
                table: entry.table,
                resource_id: entry.resource_id,
                storage_path: entry.storage.path,
                schema: entry.schema,
            });
        }
        let mut runtime = Self::new(storage_root, definitions)?;
        let storage = runtime.storage.get_mut().expect("new storage mutex");
        for (type_name, check) in checks {
            let definition = runtime
                .definitions
                .get_mut(&type_name)
                .expect("compiled type");
            let connection = storage.get(&definition.storage).expect("compiled storage");
            let scoped = validate_write_check(connection, &check)?;
            definition.write_check = Some(WriteCheck {
                view: check,
                scoped,
            });
        }
        Ok(runtime)
    }

    pub fn new(
        storage_root: impl AsRef<Path>,
        definitions: Vec<DataTypeDefinition>,
    ) -> Result<Self, FormError> {
        let storage_root = storage_root.as_ref();
        let mut prepared = HashMap::new();
        let mut storage = HashMap::<StorageKey, Connection>::new();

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
                let connection =
                    Connection::open_with_flags(&database_path, OpenFlags::SQLITE_OPEN_READ_WRITE)
                        .map_err(|error| {
                            storage_error(format!("{}: {error}", database_path.display()))
                        })?;
                storage.insert(key.clone(), connection);
            }
            let columns = schema_columns(&definition.schema)?;
            validate_table(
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
                    declares_type: definition.schema["properties"].get("type").is_some(),
                    write_check: None,
                },
            );
        }

        Ok(Self {
            definitions: prepared,
            storage: Mutex::new(storage),
        })
    }

    fn resolve_type(&self, record: &Value) -> Result<(&str, &PreparedDataType), FormError> {
        if let Some(selector) = record.get("type") {
            let type_name = selector.as_str().ok_or_else(|| {
                FormError::new("invalid_entity", "Form entity type must be a string")
            })?;
            let (type_name, definition) =
                self.definitions.get_key_value(type_name).ok_or_else(|| {
                    FormError::new("unknown_type", format!("Unknown form type: {type_name}"))
                })?;
            let validated = definition.validation_record(record, type_name);
            definition.validator.validate(&validated).map_err(|error| {
                FormError::new(
                    "schema_validation_failed",
                    format!("At ${}: {error}", error.instance_path()),
                )
            })?;
            return Ok((type_name, definition));
        }

        let matches = self
            .definitions
            .iter()
            .filter(|(type_name, definition)| {
                definition
                    .validator
                    .is_valid(&definition.validation_record(record, type_name))
            })
            .collect::<Vec<_>>();
        match matches.as_slice() {
            [] => Err(FormError::new(
                "no_matching_type",
                "Form entity does not match any form type",
            )),
            [(type_name, definition)] => Ok((type_name, definition)),
            _ => {
                let mut candidates = matches
                    .iter()
                    .map(|(name, _)| (*name).clone())
                    .collect::<Vec<_>>();
                candidates.sort_unstable();
                let mut error = FormError::new(
                    "ambiguous_type",
                    format!(
                        "Form entity matches multiple form types. Specify one of: {}",
                        candidates.join(", ")
                    ),
                );
                error.candidates = candidates;
                Err(error)
            }
        }
    }

    pub fn submit(&self, payload: Value) -> Result<Value, FormError> {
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
        for (index, mut record) in records.into_iter().enumerate() {
            let object = record.as_object_mut().ok_or_else(|| {
                FormError::new("invalid_entity", "Form entity must be an object").at(index)
            })?;
            object.remove("uuid");
            object.remove("created_at");
            let (type_name, definition) = self
                .resolve_type(&record)
                .map_err(|error| error.at(index))?;
            resolved.push((record, type_name, definition));
        }

        let storage_key = resolved[0].2.storage.clone();
        if resolved
            .iter()
            .any(|(_, _, definition)| definition.storage != storage_key)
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
            .filter_map(|(_, _, definition)| definition.write_check.as_ref())
            .collect::<BTreeSet<_>>();

        let batch_created_at = Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true);
        for (record, type_name, definition) in resolved {
            let uuid = Uuid::new_v4().to_string();
            insert_record(
                &transaction,
                &definition.table,
                &definition.columns,
                &record,
                &uuid,
                &batch_created_at,
            )?;
            let Value::Object(mut response) = record else {
                unreachable!("validated form object")
            };
            response.insert("type".into(), Value::String(type_name.to_owned()));
            response.insert("uuid".into(), Value::String(uuid));
            response.insert("created_at".into(), Value::String(batch_created_at.clone()));
            persisted.push(Value::Object(response));
        }
        let submitted_ids = checks.iter().any(|check| check.scoped).then(|| {
            let ids = persisted
                .iter()
                .map(|record| &record["uuid"])
                .collect::<Vec<_>>();
            serde_json::to_string(&ids).expect("UUIDs serialize")
        });
        for check in checks {
            let (filter, ids) = if check.scoped {
                (
                    "WHERE uuid IN (SELECT value FROM json_each(?1))",
                    submitted_ids.as_deref(),
                )
            } else {
                ("", None)
            };
            let violation: Option<String> = transaction
                .query_row(
                    &format!(
                        "SELECT message FROM \"{}\" {filter} ORDER BY message LIMIT 1",
                        check.view
                    ),
                    params_from_iter(ids),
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

fn validate_table(
    connection: &Connection,
    table: &str,
    columns: &[Column],
) -> Result<(), FormError> {
    let is_table = connection
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM main.sqlite_schema
             WHERE name = ?1 AND type = 'table' AND sql GLOB 'CREATE TABLE *')",
            [table],
            |row| row.get::<_, bool>(0),
        )
        .map_err(storage_error)?;
    let mismatch =
        |reason: &str| FormError::new("invalid_resource", format!("Form table {table}: {reason}"));
    if !is_table {
        return Err(mismatch("expected an existing SQLite table"));
    }

    let mut expected = HashMap::from([
        ("uuid", ("TEXT", true, 1)),
        ("created_at", ("TEXT", true, 0)),
    ]);
    for column in columns {
        if expected
            .insert(&column.name, (column.sql_type, column.required, 0))
            .is_some()
        {
            return Err(mismatch(&format!("reserved column {}", column.name)));
        }
    }
    let mut statement = connection
        .prepare("SELECT name, type, [notnull], pk, hidden FROM pragma_table_xinfo(?1, 'main')")
        .map_err(storage_error)?;
    let mut rows = statement.query([table]).map_err(storage_error)?;
    while let Some(row) = rows.next().map_err(storage_error)? {
        let name: String = row.get(0).map_err(storage_error)?;
        let Some((sql_type, required, primary_key)) = expected.remove(name.as_str()) else {
            return Err(mismatch(&format!("unexpected column {name}")));
        };
        let actual_type: String = row.get(1).map_err(storage_error)?;
        let actual_required: bool = row.get(2).map_err(storage_error)?;
        let actual_primary_key: i64 = row.get(3).map_err(storage_error)?;
        let hidden: i64 = row.get(4).map_err(storage_error)?;
        if !actual_type.eq_ignore_ascii_case(sql_type)
            || actual_required != required
            || actual_primary_key != primary_key
            || hidden != 0
        {
            return Err(mismatch(&format!(
                "column {name} does not match expected {sql_type}, not-null={required}, primary-key position={primary_key}"
            )));
        }
    }
    if !expected.is_empty() {
        let mut missing = expected.keys().copied().collect::<Vec<_>>();
        missing.sort_unstable();
        return Err(mismatch(&format!(
            "missing columns: {}",
            missing.join(", ")
        )));
    }
    Ok(())
}

fn validate_write_check(connection: &Connection, check: &str) -> Result<bool, FormError> {
    let is_view = connection
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM main.sqlite_schema WHERE name = ?1 AND type = 'view')",
            [check],
            |row| row.get::<_, bool>(0),
        )
        .map_err(storage_error)?;
    if !is_view {
        return Err(FormError::new(
            "invalid_resource",
            format!("Write check {check}: expected an existing SQLite view"),
        ));
    }
    connection
        .prepare(&format!("SELECT message FROM \"{check}\" LIMIT 0"))
        .map_err(|error| {
            FormError::new(
                "invalid_resource",
                format!("Write check {check}: cannot read the message column: {error}"),
            )
        })?;
    connection
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM pragma_table_info(?1) WHERE lower(name) = 'uuid')",
            [check],
            |row| row.get(0),
        )
        .map_err(storage_error)
}

fn insert_record(
    transaction: &rusqlite::Transaction<'_>,
    table: &str,
    columns: &[Column],
    record: &Value,
    uuid: &str,
    created_at: &str,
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
    transaction
        .execute(
            &format!("INSERT INTO \"{table}\" ({quoted_names}) VALUES ({placeholders})"),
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
