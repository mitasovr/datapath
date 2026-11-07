use datapath_data_contracts::{ExtractedDataset, SemanticRegistry, SemanticStatus};
use serde_json::{json, Value};

fn dataset(tables: Value) -> ExtractedDataset {
    serde_json::from_value(json!({
        "version": "extracted-dataset/v1",
        "source": {
            "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "original_name": "statement.xls",
            "media_type": "application/vnd.ms-excel",
            "byte_size": 2048
        },
        "extractor": {"id": "spreadsheet", "version": "1", "providers": []},
        "status": "accepted",
        "tables": tables,
        "quality": {"score": 1.0},
        "diagnostics": []
    }))
    .unwrap()
}

fn table(id: &str, name: &str, columns: &[&str], rows: Value) -> Value {
    json!({
        "id": id,
        "name": name,
        "columns": columns.iter().enumerate().map(|(index, name)| json!({
            "id": format!("c{index}"), "index": index, "name": name
        })).collect::<Vec<_>>(),
        "rows": rows.as_array().unwrap().iter().enumerate().map(|(row_index, row)| json!({
            "index": row_index,
            "cells": row.as_array().unwrap().iter().enumerate().map(|(column, value)| json!({
                "column_id": format!("c{column}"), "value": value, "evidence": []
            })).collect::<Vec<_>>()
        })).collect::<Vec<_>>()
    })
}

fn transaction_schema() -> Value {
    json!({
        "type": "object",
        "additionalProperties": false,
        "required": ["name", "columns", "rows"],
        "properties": {
            "name": {"const": "Transactions"},
            "columns": {
                "type": "array",
                "prefixItems": [{"const": "Date"}, {"const": "Description"}, {"const": "Amount"}],
                "items": false
            },
            "rows": {
                "type": "array",
                "items": {
                    "type": "array",
                    "prefixItems": [{"type": "string"}, {"type": "string"}, {"type": "number"}],
                    "items": false
                }
            }
        }
    })
}

fn registry(formats: Vec<Value>) -> SemanticRegistry {
    SemanticRegistry::from_value(json!({"version": 1, "formats": formats})).unwrap()
}

fn bank_format(id: &str) -> Value {
    json!({
        "id": id,
        "version": "1.0.0",
        "tables": [
            {"role": "transaction_history", "min": 1, "max": 2, "schema": transaction_schema()},
            {"role": "account_metadata", "min": 0, "max": 1, "schema": {
                "type": "object",
                "required": ["name", "columns"],
                "properties": {
                    "name": {"const": "Account"},
                    "columns": {"const": ["Field", "Value"]}
                }
            }}
        ]
    })
}

#[test]
fn matches_a_multitable_file_and_assigns_semantic_roles() {
    let registry = registry(vec![bank_format("bank-a")]);
    let input = dataset(json!([
        table(
            "t1",
            "Transactions",
            &["Date", "Description", "Amount"],
            json!([["2026-10-30", "Coffee", -4.5]])
        ),
        table(
            "t2",
            "Account",
            &["Field", "Value"],
            json!([["Currency", "EUR"]])
        )
    ]));

    let resolution = registry.resolve(&input);

    assert_eq!(resolution.status, SemanticStatus::Matched);
    let selected = resolution.selected.unwrap();
    assert_eq!(selected.id, "bank-a");
    assert_eq!(selected.table_roles["t1"], "transaction_history");
    assert_eq!(selected.table_roles["t2"], "account_metadata");
}

#[test]
fn accepts_multiple_tables_of_one_role_within_declared_cardinality() {
    let registry = registry(vec![bank_format("bank-a")]);
    let transaction = |id: &str| {
        table(
            id,
            "Transactions",
            &["Date", "Description", "Amount"],
            json!([["2026-10-30", "Coffee", -4.5]]),
        )
    };
    let input = dataset(json!([transaction("t1"), transaction("t2")]));

    let resolution = registry.resolve(&input);

    assert_eq!(resolution.status, SemanticStatus::Matched);
    assert!(resolution
        .selected
        .unwrap()
        .table_roles
        .values()
        .all(|role| role == "transaction_history"));

    let too_many = dataset(json!([
        transaction("t1"),
        transaction("t2"),
        transaction("t3")
    ]));
    assert_eq!(registry.resolve(&too_many).status, SemanticStatus::NoMatch);
}

#[test]
fn rejects_wrong_columns_types_missing_tables_and_row_arity() {
    let registry = registry(vec![bank_format("bank-a")]);
    for tables in [
        json!([table(
            "t",
            "Transactions",
            &["Date", "Amount", "Extra"],
            json!([["2026-10-30", -4.5, "x"]])
        )]),
        json!([table(
            "t",
            "Transactions",
            &["Date", "Description", "Amount"],
            json!([["2026-10-30", "Coffee", "-4.5"]])
        )]),
        json!([table(
            "t",
            "Transactions",
            &["Date", "Description", "Amount"],
            json!([["2026-10-30", "Coffee"]])
        )]),
        json!([]),
    ] {
        let resolution = registry.resolve(&dataset(tables));
        assert_eq!(resolution.status, SemanticStatus::NoMatch, "{resolution:?}");
        assert!(!resolution.diagnostics.is_empty());
    }
}

#[test]
fn reports_multiple_source_formats_as_ambiguous_in_deterministic_order() {
    let registry = registry(vec![bank_format("z-bank"), bank_format("a-bank")]);
    let input = dataset(json!([table(
        "t",
        "Transactions",
        &["Date", "Description", "Amount"],
        json!([["2026-10-30", "Coffee", -4.5]])
    )]));

    let resolution = registry.resolve(&input);

    assert_eq!(resolution.status, SemanticStatus::Ambiguous);
    assert!(resolution.selected.is_none());
    assert_eq!(
        resolution
            .candidates
            .iter()
            .map(|item| item.id.as_str())
            .collect::<Vec<_>>(),
        vec!["a-bank", "z-bank"]
    );
}
