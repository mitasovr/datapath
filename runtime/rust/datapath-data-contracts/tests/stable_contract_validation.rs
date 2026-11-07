use datapath_data_contracts::{StableContractRegistry, StableContractStatus};
use serde_json::{json, Value};

fn transaction_schema() -> Value {
    serde_json::from_str(datapath_data_contracts::TRANSACTION_V1_SCHEMA).unwrap()
}

fn registry() -> StableContractRegistry {
    StableContractRegistry::from_value(json!({
        "version": 1,
        "contracts": [{
            "id": "transactions",
            "version": "v1",
            "schema": transaction_schema()
        }]
    }))
    .unwrap()
}

fn valid_row(id: &str) -> Value {
    json!({
        "contract": "transactions/v1",
        "id": id,
        "provenance": {
            "source_file_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "source_format_id": "bank-a",
            "source_format_version": "1",
            "source_table_id": "transactions",
            "source_row_index": 0
        },
        "subject_id": "roman",
        "provider_id": "bank-a",
        "occurred_at": "2026-10-30T06:46:00Z",
        "value": -2.0,
        "currency": "EUR",
        "unique_key": format!("key-{id}")
    })
}

#[test]
fn validates_materialized_view_rows_and_accepts_an_empty_view() {
    let registry = registry();
    let accepted = registry.validate_rows(
        "transactions",
        "v1",
        "bank_a_transactions_staging",
        &[valid_row("11111111-1111-4111-8111-111111111111")],
    );
    assert_eq!(accepted.status, StableContractStatus::Accepted);
    assert!(accepted.diagnostics.is_empty());

    let empty = registry.validate_rows("transactions", "v1", "bank_a_transactions_staging", &[]);
    assert_eq!(empty.status, StableContractStatus::Accepted);
}

#[test]
fn reports_every_invalid_row_with_stable_row_and_json_paths() {
    let registry = registry();
    let mut first = valid_row("11111111-1111-4111-8111-111111111111");
    first.as_object_mut().unwrap().remove("currency");
    let mut second = valid_row("22222222-2222-4222-8222-222222222222");
    second["currency"] = json!("euro");
    second["unexpected"] = json!(true);

    let result = registry.validate_rows(
        "transactions",
        "v1",
        "bank_a_transactions_staging",
        &[first, second],
    );

    assert_eq!(result.status, StableContractStatus::Rejected);
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.row_index == Some(0)));
    assert!(result
        .diagnostics
        .iter()
        .any(|item| { item.row_index == Some(1) && item.instance_path == "/currency" }));
    assert!(result.diagnostics.iter().all(|item| {
        item.contract_id == "transactions"
            && item.contract_version == "v1"
            && item.view == "bank_a_transactions_staging"
    }));
    let order = result
        .diagnostics
        .iter()
        .map(|item| (item.row_index, item.instance_path.clone()))
        .collect::<Vec<_>>();
    let mut sorted = order.clone();
    sorted.sort();
    assert_eq!(order, sorted);
}

#[test]
fn rejects_an_unknown_contract_before_validating_rows() {
    let result = registry().validate_rows("transactions", "v2", "staging", &[json!({})]);

    assert_eq!(result.status, StableContractStatus::UnknownContract);
    assert_eq!(result.diagnostics.len(), 1);
    assert_eq!(result.diagnostics[0].code, "STABLE_CONTRACT_UNKNOWN");
    assert_eq!(result.diagnostics[0].row_index, None);
}
