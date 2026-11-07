use datapath_data_contracts::{
    validate_contract_mapping_sqlite, ContractMappingRegistry, MappingValidationStatus,
    SqlAssertionSet, StableContractRegistry, TRANSACTION_V1_SCHEMA,
};
use rusqlite::Connection;
use serde_json::{json, Value};

fn mapping() -> datapath_data_contracts::ContractMapping {
    ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [{
            "resourceId": "banking",
            "id": "bank_a_transactions",
            "version": "1",
            "status": "active",
            "sourceFormat": {"id": "bank_a", "version": "1"},
            "targetContract": {"id": "transactions", "version": "v1"},
            "view": "bank_a_transactions_v1",
            "confidence": 1.0,
            "fields": [{"target": "value", "sources": ["debit"], "expression": "-debit", "conversion": "signed debit"}],
            "assumptions": [],
            "diagnostics": []
        }]
    }))
    .unwrap()
    .resolve("bank_a", "1", "transactions", "v1")
    .selected
    .unwrap()
}

fn contracts() -> StableContractRegistry {
    StableContractRegistry::from_value(json!({
        "version": 1,
        "contracts": [{
            "id": "transactions", "version": "v1",
            "schema": serde_json::from_str::<Value>(TRANSACTION_V1_SCHEMA).unwrap()
        }]
    }))
    .unwrap()
}

fn assertions() -> SqlAssertionSet {
    SqlAssertionSet::from_value(json!({
        "version": 1,
        "dialect": "sqlite",
        "view": "bank_a_transactions_v1",
        "assertions": [
            {"id": "key_present", "type": "non_null", "column": "unique_key"},
            {"id": "key_unique", "type": "unique", "columns": ["unique_key"], "scope": ["provider_id", "subject_id"]}
        ]
    }))
    .unwrap()
}

#[test]
fn materializes_a_transaction_view_with_sign_currency_and_nullable_fields() {
    let connection = Connection::open_in_memory().unwrap();
    connection
        .execute_batch(
            "CREATE TABLE raw_transactions (debit REAL, currency TEXT, merchant TEXT);
         INSERT INTO raw_transactions VALUES (2.0, 'eur', NULL);
         CREATE VIEW bank_a_transactions_v1 AS
         SELECT
           'transactions/v1' AS contract,
           '11111111-1111-4111-8111-111111111111' AS id,
           json_object(
             'source_file_sha256', printf('%064d', 0),
             'source_format_id', 'bank_a',
             'source_format_version', '1',
             'source_table_id', 'transactions',
             'source_row_index', 0
           ) AS provenance,
           'roman' AS subject_id,
           'bank-a' AS provider_id,
           '2026-10-30T04:46:00Z' AS occurred_at,
           -debit AS value,
           upper(currency) AS currency,
           'key-1' AS unique_key,
           merchant AS merchant
         FROM raw_transactions;",
        )
        .unwrap();

    let result =
        validate_contract_mapping_sqlite(&connection, &mapping(), &contracts(), &assertions())
            .unwrap();

    assert_eq!(result.status, MappingValidationStatus::Accepted);
    assert_eq!(result.rows[0]["value"], -2.0);
    assert_eq!(result.rows[0]["currency"], "EUR");
    assert_eq!(result.rows[0]["merchant"], Value::Null);
    assert!(result.rows[0]["provenance"].is_object());
}

#[test]
fn contract_or_assertion_failure_blocks_mapping_activation() {
    let connection = Connection::open_in_memory().unwrap();
    connection
        .execute_batch(
            "CREATE VIEW bank_a_transactions_v1 AS
         SELECT 'transactions/v1' AS contract,
                'not-a-uuid' AS id,
                'roman' AS subject_id,
                'bank-a' AS provider_id,
                '2026-10-30T04:46:00Z' AS occurred_at,
                -2.0 AS value,
                'EUR' AS currency,
                NULL AS unique_key;",
        )
        .unwrap();

    let result =
        validate_contract_mapping_sqlite(&connection, &mapping(), &contracts(), &assertions())
            .unwrap();

    assert_eq!(result.status, MappingValidationStatus::Rejected);
    assert!(!result.diagnostics.is_empty());
}
