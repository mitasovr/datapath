//! The Form API owns validation, UUIDs and timestamps. Only the authenticated
//! DuckDB service opens the database or constructs SQL.
use super::*;
use serde_json::json;
use std::time::Duration;

fn request(resource: &str, body: Value) -> Result<Value, FormError> {
    let unavailable = || storage_error("DuckDB service unavailable");
    let base = std::env::var("DUCKDB_SERVICE_URL").map_err(|_| unavailable())?;
    let token = fs::read_to_string(std::env::var_os("DUCKDB_TOKEN_FILE").ok_or_else(unavailable)?)
        .map_err(|_| unavailable())?;
    if token.len() != 64 || !token.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(unavailable());
    }
    // Synchronous registry construction can run inside Tokio at startup.
    // Keep reqwest's blocking runtime off the async executor. Never retry
    // an append when the outcome of an earlier request is unknown.
    let url = format!("{base}/internal/{resource}/journal");
    std::thread::Builder::new()
        .spawn(move || {
            let client = reqwest::blocking::Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .retry(reqwest::retry::never())
                .connect_timeout(Duration::from_secs(3))
                .timeout(Duration::from_secs(35))
                .build()
                .map_err(|_| unavailable())?;
            let response = client
                .post(url)
                .bearer_auth(token)
                .json(&body)
                .send()
                .map_err(|_| unavailable())?;
            if !response.status().is_success() {
                return Err(unavailable());
            }
            response.json().map_err(|_| unavailable())
        })
        .map_err(|_| unavailable())?
        .join()
        .map_err(|_| unavailable())?
}

// Pin the compiled registry across schema checks and each subsequent
// submission, without sending a filename or column names to the service.
fn contract(resource: &str, file: &str, table: &str, columns: &[Column]) -> String {
    use sha2::{Digest, Sha256};
    let mut names: Vec<_> = columns.iter().map(|c| &c.name).collect();
    names.sort();
    let bytes = serde_json::to_vec(&(format!("dp_{resource}"), file, table, names))
        .expect("serializable column names");
    format!("{:x}", Sha256::digest(bytes))
}

pub(super) fn validate(
    resource: &str,
    name: &str,
    relative: &str,
    table: &str,
    columns: &[Column],
) -> Result<(), FormError> {
    let invalid = || {
        FormError::new(
            "invalid_resource",
            format!("Invalid DuckDB journal table {table}"),
        )
    };
    if !relative.ends_with(".duckdb") || relative.contains(['/', '\\']) {
        return Err(invalid());
    }

    let response = request(resource, json!({"action":"describe","type":name}))?;
    if response["contract"] != contract(resource, relative, table, columns) {
        return Err(invalid());
    }
    let actual = response["fields"].as_array().ok_or_else(invalid)?;
    let mut expected = HashMap::from([
        ("uuid", ("VARCHAR", true)),
        ("created_at", ("VARCHAR", true)),
        ("event_order", ("BIGINT", true)),
    ]);
    for column in columns {
        let kind = match column.sql_type {
            "INTEGER" => "INTEGER",
            "REAL" => "DOUBLE",
            _ => "VARCHAR",
        };
        if expected
            .insert(&column.name, (kind, column.required))
            .is_some()
        {
            return Err(invalid());
        }
    }
    for field in actual {
        let name = field["column_name"].as_str().ok_or_else(invalid)?;
        let (kind, required) = expected.remove(name).ok_or_else(invalid)?;
        if field["column_type"] != kind
            || (field["null"] == "NO") != required
            || (field["key"] == "PRI") != (name == "uuid")
            || (name == "event_order"
                && !field["default"]
                    .as_str()
                    .is_some_and(|s| s.starts_with("nextval(")))
        {
            return Err(invalid());
        }
    }
    if !expected.is_empty() {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn submit(rows: Vec<(Value, &str, &PreparedDataType)>) -> Result<Vec<Value>, FormError> {
    let storage = &rows[0].2.storage;
    let timestamp = Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true);
    let mut contracts = BTreeMap::new();
    let mut events = Vec::with_capacity(rows.len());
    for (record, name, definition) in rows {
        if !definition.duckdb || &definition.storage != storage {
            return Err(FormError::new(
                "incompatible_storage",
                "DuckDB requires one database",
            ));
        }
        contracts.entry(name).or_insert_with(|| {
            contract(
                &storage.resource_id,
                &storage.path,
                &definition.table,
                &definition.columns,
            )
        });
        events.push(persisted_record(
            record,
            name,
            Uuid::new_v4().to_string(),
            &timestamp,
        ));
    }
    let response = request(
        &storage.resource_id,
        json!({"action":"append","events":events,"contracts":contracts}),
    )?;
    if response["inserted"] != events.len() {
        return Err(storage_error("Invalid DuckDB acknowledgement"));
    }
    Ok(events)
}
