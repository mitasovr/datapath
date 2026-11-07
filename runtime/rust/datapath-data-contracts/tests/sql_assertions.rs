use datapath_data_contracts::{SqlAssertionSet, SqlAssertionStatus};
use rusqlite::Connection;
use serde_json::json;

fn database() -> Connection {
    let connection = Connection::open_in_memory().unwrap();
    connection
        .execute_batch(
            "CREATE TABLE staging (
                provider_id TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                unique_key TEXT,
                occurrence_key TEXT NOT NULL
             );",
        )
        .unwrap();
    connection
}

fn assertions() -> SqlAssertionSet {
    SqlAssertionSet::from_value(json!({
        "version": 1,
        "dialect": "sqlite",
        "view": "staging",
        "assertions": [
            {"id": "unique_key_present", "type": "non_null", "column": "unique_key"},
            {
                "id": "unique_within_owner",
                "type": "unique",
                "columns": ["unique_key"],
                "scope": ["provider_id", "subject_id"]
            }
        ]
    }))
    .unwrap()
}

#[test]
fn detects_empty_keys_and_duplicates_with_stable_diagnostics() {
    let connection = database();
    connection
        .execute_batch(
            "INSERT INTO staging VALUES
          ('bank-a', 'roman', NULL, '1'),
          ('bank-a', 'roman', '', '2'),
          ('bank-a', 'roman', 'same', '3'),
          ('bank-a', 'roman', 'same', '4');",
        )
        .unwrap();

    let result = assertions().evaluate_sqlite(&connection).unwrap();

    assert_eq!(result.status, SqlAssertionStatus::Rejected);
    assert_eq!(result.diagnostics[0].assertion_id, "unique_key_present");
    assert_eq!(result.diagnostics[0].violation_count, 2);
    assert_eq!(result.diagnostics[1].assertion_id, "unique_within_owner");
    assert_eq!(result.diagnostics[1].violation_count, 1);
}

#[test]
fn respects_scope_and_preserves_distinct_occurrences() {
    let connection = database();
    connection
        .execute_batch(
            "INSERT INTO staging VALUES
          ('bank-a', 'roman', 'payment-1', 'occurrence-1'),
          ('bank-a', 'anna', 'payment-1', 'occurrence-1'),
          ('bank-b', 'roman', 'payment-1', 'occurrence-1'),
          ('bank-a', 'roman', 'payment-2', 'occurrence-1'),
          ('bank-a', 'roman', 'payment-3', 'occurrence-2');",
        )
        .unwrap();

    let result = assertions().evaluate_sqlite(&connection).unwrap();

    assert_eq!(result.status, SqlAssertionStatus::Accepted);
    assert!(result.diagnostics.is_empty());
}

#[test]
fn rejects_unsafe_identifiers_unknown_types_and_dialects() {
    for declaration in [
        json!({"version": 1, "dialect": "sqlite", "view": "staging;drop", "assertions": []}),
        json!({"version": 1, "dialect": "postgres", "view": "staging", "assertions": []}),
        json!({"version": 1, "dialect": "sqlite", "view": "staging", "assertions": [
            {"id": "x", "type": "raw_sql", "query": "select 1"}
        ]}),
    ] {
        assert!(SqlAssertionSet::from_value(declaration).is_err());
    }
}
