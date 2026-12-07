use datapath_extract::{compile_format_yaml, TableInput};
use serde_json::{json, Value};

const ICARD_FORMAT: &str = include_str!("fixtures/icard-monthly-statement.yaml");
const ICARD_INPUT: &str = include_str!("fixtures/icard-input.json");
const ICARD_EXPECTED: &str = include_str!("fixtures/icard-expected.json");
const MERIDIAN_FORMAT: &str = include_str!("fixtures/meridian-salary-account.yaml");
const MERIDIAN_INPUT: &str = include_str!("fixtures/meridian-input.json");
const MERIDIAN_EXPECTED: &str = include_str!("fixtures/meridian-expected.json");
const GROUPED_FORMAT: &str = include_str!("fixtures/grouped-rows.yaml");

fn extract(format: &str, input: &str) -> datapath_extract::TableExtractionResult {
    let compiled = compile_format_yaml(format).unwrap();
    let input: TableInput = serde_json::from_str(input).unwrap();
    compiled.extract(&input)
}

#[test]
fn matches_the_synthetic_icard_expenses() {
    let expected: Vec<Value> = serde_json::from_str(ICARD_EXPECTED).unwrap();
    assert!(!expected.is_empty());
    assert!(
        expected.iter().all(|record| {
            record["description"]
                .as_str()
                .is_some_and(|description| description.starts_with("Synthetic "))
                && record["credit"] == "0.00"
                && record["debit"]
                    .as_str()
                    .and_then(|debit| debit.parse::<f64>().ok())
                    .is_some_and(|debit| debit > 0.0)
        }),
        "iCard fixture must contain only synthetic expenses"
    );

    let result = extract(ICARD_FORMAT, ICARD_INPUT);

    assert_eq!(result.status, "accepted", "{:?}", result.diagnostics);
    assert_eq!(result.records, expected);
}

#[test]
fn matches_the_existing_meridian_runtime_fixture() {
    let expected: Vec<Value> = serde_json::from_str(MERIDIAN_EXPECTED).unwrap();

    let result = extract(MERIDIAN_FORMAT, MERIDIAN_INPUT);

    assert_eq!(result.status, "accepted", "{:?}", result.diagnostics);
    assert_eq!(result.records, expected);
    let serialized = serde_json::to_value(&result).unwrap();
    assert!(serialized["evidence"]["records.0.descriptionLines"].is_array());
}

#[test]
fn enforces_the_declared_dataset_count_assertion() {
    let compiled = compile_format_yaml(MERIDIAN_FORMAT).unwrap();
    let mut input: TableInput = serde_json::from_str(MERIDIAN_INPUT).unwrap();
    input.physical_rows.truncate(2);

    let result = compiled.extract(&input);

    assert_eq!(result.status, "rejected");
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "UNEXPECTED_TRANSACTION_COUNT"));
}

#[test]
fn validates_records_against_the_resolved_output_schema() {
    let compiled = compile_format_yaml(ICARD_FORMAT).unwrap();
    let input: TableInput = serde_json::from_str(ICARD_INPUT).unwrap();
    let incompatible_schema = json!({
        "type": "array",
        "items": {
            "type": "object",
            "required": ["impossibleField"],
            "properties": {"impossibleField": {"type": "string"}}
        }
    });

    let result = compiled.extract_validated(&input, &incompatible_schema);

    assert_eq!(result.status, "invalid_output");
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "OUTPUT_SCHEMA_INVALID"));
}

#[test]
fn reports_orphan_unmatched_and_ambiguous_rows() {
    let compiled = compile_format_yaml(GROUPED_FORMAT).unwrap();
    let input: TableInput = serde_json::from_value(json!({
        "physicalRows": [
            ["", "", "", "orphan", ""],
            ["not-an-id", "", "", "unmatched", ""]
        ]
    }))
    .unwrap();

    let result = compiled.extract(&input);

    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "ORPHAN_CONTINUATION_ROW"));
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "UNMATCHED_PHYSICAL_ROW"));

    let ambiguous = GROUPED_FORMAT.replacen(
        "    reference:\n",
        "    duplicateMain:\n      when: {item: primary}\n    reference:\n",
        1,
    );
    let compiled = compile_format_yaml(&ambiguous).unwrap();
    let input: TableInput =
        serde_json::from_str(r#"{"physicalRows":[["1","2026-10-20","First","12.50","EUR"]]}"#)
            .unwrap();

    let result = compiled.extract(&input);

    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "AMBIGUOUS_ITEM_CLASS"));
}
