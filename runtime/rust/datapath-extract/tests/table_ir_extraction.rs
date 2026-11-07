use datapath_extract::{compile_format_yaml, TableInput};
use serde_json::Value;

const FORMAT: &str = include_str!("fixtures/grouped-rows.yaml");
const INPUT: &str = include_str!("fixtures/grouped-rows-input.json");
const EXPECTED: &str = include_str!("fixtures/grouped-rows-expected.json");

#[test]
fn extracts_grouped_rows_with_records_evidence_and_trace() {
    let format = compile_format_yaml(FORMAT).unwrap();
    let input: TableInput = serde_json::from_str(INPUT).unwrap();
    let expected: Vec<Value> = serde_json::from_str(EXPECTED).unwrap();

    let result = format.extract(&input);

    assert_eq!(result.status, "accepted");
    assert_eq!(result.records, expected);
    assert_eq!(result.quality.score, 1.0);
    assert!(result.diagnostics.is_empty());
    assert_eq!(result.trace.groups.len(), 2);
    assert_eq!(result.trace.groups[0].physical_rows, [0, 1, 2]);
    assert_eq!(result.trace.groups[1].physical_rows, [3, 4, 5]);
    assert_eq!(result.evidence["records.0.refId"]["physicalRow"], 1);
    assert_eq!(result.evidence["records.0.refId"]["capture"], "refId");
    assert_eq!(
        result.evidence["records.1.note"]["raw"],
        Value::String("note 2".into())
    );
}

#[test]
fn compiler_rejects_unknown_columns_and_invalid_regex() {
    let unknown_column = FORMAT.replacen("column: title", "column: missing", 1);
    let diagnostics = compile_format_yaml(&unknown_column).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_UNKNOWN_COLUMN"));

    let invalid_regex = FORMAT.replacen("'^ref\\s+id\\s+(?<refId>.+)$'", "'['", 1);
    let diagnostics = compile_format_yaml(&invalid_regex).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_INVALID_REGEX"));
}

#[test]
fn required_field_failure_rejects_the_record() {
    let format = compile_format_yaml(FORMAT).unwrap();
    let mut input: TableInput = serde_json::from_str(INPUT).unwrap();
    input.physical_rows[0][2] = Value::String(String::new());

    let result = format.extract(&input);

    assert_eq!(result.status, "rejected");
    assert!(result.records.is_empty());
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "FIELD_REQUIRED" && item.field.as_deref() == Some("title")));
}
