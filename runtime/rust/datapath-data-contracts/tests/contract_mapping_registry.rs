use datapath_data_contracts::{ContractMappingRegistry, ContractMappingStatus};
use serde_json::json;

fn mapping(id: &str, status: &str, confidence: f64) -> serde_json::Value {
    json!({
        "resourceId": "banking",
        "id": id,
        "version": "1",
        "status": status,
        "sourceFormat": {"id": "bank_a_statement", "version": "1"},
        "targetContract": {"id": "transactions", "version": "v1"},
        "view": "bank_a_transactions_v1",
        "confidence": confidence,
        "fields": [{
            "target": "value",
            "sources": ["debit"],
            "expression": "-debit",
            "conversion": "signed debit"
        }],
        "assumptions": ["debit is a positive magnitude"],
        "diagnostics": []
    })
}

#[test]
fn resolves_one_active_mapping_and_exposes_an_atomic_revision() {
    let registry = ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [mapping("bank_a_transactions", "active", 0.98)]
    }))
    .unwrap();

    let resolution = registry.resolve("bank_a_statement", "1", "transactions", "v1");

    assert_eq!(resolution.status, ContractMappingStatus::Matched);
    let selected = resolution.selected.unwrap();
    assert_eq!(selected.view, "bank_a_transactions_v1");
    let revision = selected.mapping_revision();
    assert_eq!(revision.revision_id, "banking:bank_a_transactions:1");
    assert_eq!(revision.source_format_id, "bank_a_statement");
}

#[test]
fn confirmation_and_multiple_active_candidates_block_automatic_activation() {
    let confirmation = ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [mapping("bank_a_transactions", "needs_confirmation", 0.7)]
    }))
    .unwrap();
    assert_eq!(
        confirmation
            .resolve("bank_a_statement", "1", "transactions", "v1")
            .status,
        ContractMappingStatus::NeedsConfirmation
    );

    let ambiguous = ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [
            mapping("bank_a_transactions", "active", 0.98),
            mapping("bank_a_transactions_copy", "active", 0.95)
        ]
    }))
    .unwrap();
    assert_eq!(
        ambiguous
            .resolve("bank_a_statement", "1", "transactions", "v1")
            .status,
        ContractMappingStatus::Ambiguous
    );
}

#[test]
fn resolves_mapping_lifecycle_from_source_identity_without_guessing_target() {
    let registry = ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [mapping("bank_a_transactions", "needs_confirmation", 0.7)]
    }))
    .unwrap();

    let resolution = registry.resolve_source("bank_a_statement", "1");

    assert_eq!(resolution.status, ContractMappingStatus::NeedsConfirmation);
    assert_eq!(resolution.candidates.len(), 1);
    assert_eq!(resolution.candidates[0].target_contract.id, "transactions");
}

#[test]
fn incompatible_source_or_contract_has_no_match() {
    let registry = ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [mapping("bank_a_transactions", "active", 0.98)]
    }))
    .unwrap();

    assert_eq!(
        registry
            .resolve("other_bank", "1", "transactions", "v1")
            .status,
        ContractMappingStatus::NoMatch
    );
    assert_eq!(
        registry
            .resolve("bank_a_statement", "1", "receipts", "v1")
            .status,
        ContractMappingStatus::NoMatch
    );
}

#[test]
fn rejects_invalid_confidence_duplicate_targets_and_active_diagnostics() {
    let mut invalid = mapping("bank_a_transactions", "active", 1.2);
    invalid["fields"] = json!([
        {"target": "value", "sources": ["debit"], "expression": "-debit", "conversion": "signed debit"},
        {"target": "value", "sources": ["credit"], "expression": "credit", "conversion": "signed credit"}
    ]);
    invalid["diagnostics"] = json!([{"code": "UNRESOLVED", "message": "still ambiguous"}]);

    assert!(ContractMappingRegistry::from_value(json!({
        "version": 1,
        "mappings": [invalid]
    }))
    .is_err());
}
