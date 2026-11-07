use std::fs;
use std::path::{Path, PathBuf};

use datapath_data_contracts::{ExtractedDataset, TransactionV1};
use jsonschema::Validator;
use serde_json::Value;

fn contract_path(relative: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join(relative)
}

fn load_json(relative: &str) -> Value {
    let path = contract_path(relative);
    serde_json::from_str(
        &fs::read_to_string(&path)
            .unwrap_or_else(|error| panic!("failed to read {}: {error}", path.display())),
    )
    .unwrap_or_else(|error| panic!("failed to parse {}: {error}", path.display()))
}

fn validator(relative: &str) -> Validator {
    jsonschema::options()
        .should_validate_formats(true)
        .build(&load_json(relative))
        .expect("valid JSON Schema")
}

#[test]
fn extracted_dataset_fixtures_validate_and_round_trip() {
    let schema = validator("schemas/extracted-dataset-v1.schema.json");
    for fixture in [
        "fixtures/extracted-dataset-spreadsheet.json",
        "fixtures/extracted-dataset-pdf.json",
    ] {
        let value = load_json(fixture);
        assert!(schema.is_valid(&value), "{fixture} must satisfy the schema");
        let contract: ExtractedDataset = serde_json::from_value(value.clone()).unwrap();
        assert_eq!(serde_json::to_value(contract).unwrap(), value);
    }
}

#[test]
fn extracted_dataset_schema_rejects_invalid_boundaries() {
    let schema = validator("schemas/extracted-dataset-v1.schema.json");
    for fixture in [
        "fixtures/invalid/extracted-dataset-bad-sha.json",
        "fixtures/invalid/extracted-dataset-bad-evidence.json",
        "fixtures/invalid/extracted-dataset-unknown-version.json",
    ] {
        assert!(!schema.is_valid(&load_json(fixture)), "{fixture} must fail");
    }
}

#[test]
fn transaction_fixtures_validate_and_round_trip() {
    let schema = validator("schemas/transaction-v1.schema.json");
    for fixture in [
        "fixtures/transaction-v1-minimal.json",
        "fixtures/transaction-v1-full.json",
    ] {
        let value = load_json(fixture);
        assert!(schema.is_valid(&value), "{fixture} must satisfy the schema");
        let contract: TransactionV1 = serde_json::from_value(value.clone()).unwrap();
        assert_eq!(serde_json::to_value(contract).unwrap(), value);
    }
}

#[test]
fn transaction_schema_rejects_invalid_boundaries() {
    let schema = validator("schemas/transaction-v1.schema.json");
    for fixture in [
        "fixtures/invalid/transaction-bad-currency.json",
        "fixtures/invalid/transaction-bad-date.json",
        "fixtures/invalid/transaction-empty-unique-key.json",
        "fixtures/invalid/transaction-extra-field.json",
        "fixtures/invalid/transaction-unknown-version.json",
    ] {
        assert!(!schema.is_valid(&load_json(fixture)), "{fixture} must fail");
    }
}
