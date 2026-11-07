use datapath_extract::{FormatRegistry, LayoutDocument, RegistryStatus, TableInput};
use serde_json::{json, Value};

const ICARD_FORMAT: &str = include_str!("fixtures/icard-monthly-statement.yaml");
const MERIDIAN_FORMAT: &str = include_str!("fixtures/meridian-salary-account.yaml");
const MERIDIAN_LAYOUT: &str = include_str!("fixtures/meridian-layout.json");
const MERIDIAN_EXPECTED: &str = include_str!("fixtures/meridian-expected.json");
const MERIDIAN_SCHEMA: &str = include_str!("fixtures/meridian-schema.json");

fn observation(id: &str, text: &str) -> Value {
    json!({
        "id": id,
        "source": "native",
        "provider": {"id": "fixture", "version": "1"},
        "kind": "token",
        "page": 1,
        "bbox": [0.1, 0.1, 0.2, 0.2],
        "text": text
    })
}

fn document(texts: &[&str]) -> LayoutDocument {
    serde_json::from_value(json!({
        "version": 0,
        "source": {"kind": "pdf", "sha256": "fixture"},
        "pages": [{"number": 1, "width": 100, "height": 100}],
        "observations": texts
            .iter()
            .enumerate()
            .map(|(index, text)| observation(&format!("o{index}"), text))
            .collect::<Vec<_>>(),
        "tables": []
    }))
    .unwrap()
}

#[test]
fn resolves_explicit_matchers_and_header_signatures() {
    let mut registry = FormatRegistry::new();
    registry.register_yaml(ICARD_FORMAT, None).unwrap();
    registry.register_yaml(MERIDIAN_FORMAT, None).unwrap();

    let icard = registry.resolve(&document(&["Statement", "Ordered via", "Exch. rate"]));
    assert_eq!(icard.status, RegistryStatus::Matched);
    assert_eq!(icard.selected.unwrap().id, "icard-monthly-statement");

    let meridian = registry.resolve(&document(&[
        "D AT E",
        "D E S C R I P T I O N",
        "D E P O S I T",
        "W I T H D R A W A L",
        "B A L A N C E",
    ]));
    assert_eq!(meridian.status, RegistryStatus::Matched);
    assert_eq!(meridian.selected.unwrap().id, "meridian-salary-account");
}

#[test]
fn automatically_extracts_the_real_meridian_layout() {
    let mut registry = FormatRegistry::new();
    let schema: Value = serde_json::from_str(MERIDIAN_SCHEMA).unwrap();
    registry
        .register_yaml(MERIDIAN_FORMAT, Some(schema))
        .unwrap();
    let layout: LayoutDocument = serde_json::from_str(MERIDIAN_LAYOUT).unwrap();
    let expected: Vec<Value> = serde_json::from_str(MERIDIAN_EXPECTED).unwrap();

    let result = registry.extract_layout(&layout);

    assert_eq!(result.resolution.status, RegistryStatus::Matched);
    assert_eq!(
        result.resolution.selected.as_ref().unwrap().id,
        "meridian-salary-account"
    );
    let extraction = result.extraction.unwrap();
    assert_eq!(
        extraction.status, "accepted",
        "{:?}",
        extraction.diagnostics
    );
    assert_eq!(extraction.records, expected);
}

#[test]
fn reports_unknown_ambiguous_and_duplicate_formats() {
    let mut registry = FormatRegistry::new();
    registry.register_yaml(ICARD_FORMAT, None).unwrap();
    assert_eq!(
        registry.resolve(&document(&["unrelated"])).status,
        RegistryStatus::UnknownFormat
    );

    let duplicate_match =
        ICARD_FORMAT.replacen("id: icard-monthly-statement", "id: icard-monthly-copy", 1);
    registry.register_yaml(&duplicate_match, None).unwrap();
    let ambiguous = registry.resolve(&document(&["Statement", "Ordered via", "Exch. rate"]));
    assert_eq!(ambiguous.status, RegistryStatus::AmbiguousFormat);
    assert_eq!(ambiguous.candidates.len(), 2);
    assert!(ambiguous.selected.is_none());

    let diagnostics = registry.register_yaml(ICARD_FORMAT, None).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_DUPLICATE_ID_VERSION"));
}

#[test]
fn resolves_and_extracts_normalized_spreadsheet_tables() {
    let format = r#"version: 0
id: spreadsheet-statement
formatVersion: 1.0.0
input: {accepts: [table-ir]}
layout:
  columns:
    - {id: date, index: 0, header: {text: Date}}
    - {id: description, index: 1, header: {text: Description}}
    - {id: amount, index: 2, header: {text: Amount}}
records:
  source: physicalRows
  group:
    startWhen: {column: date, matches: {type: text}}
    continueWhile: {column: date, empty: true}
  fields:
    date: {select: {item: primary, column: date}, parse: text, required: true}
    description: {select: {item: primary, column: description}, parse: text}
    amount: {select: {item: primary, column: amount}, parse: money}
output: {mode: records, schema: {file: output.json}}
"#;
    let mut registry = FormatRegistry::new();
    registry
        .register_yaml(format, Some(json!({"type": "array"})))
        .unwrap();
    let table = TableInput {
        physical_rows: vec![json!(["2026-10-20", "Coffee", "-4.50"])
            .as_array()
            .unwrap()
            .clone()],
    };

    let result = registry.extract_table(
        &["Date".into(), "Description".into(), "Amount".into()],
        &table,
    );

    assert_eq!(result.resolution.status, RegistryStatus::Matched);
    assert_eq!(result.extraction.unwrap().records[0]["amount"], -4.5);
    assert_eq!(
        registry.resolve_table(&["Unrelated".into()]).status,
        RegistryStatus::UnknownFormat
    );
}

#[test]
fn table_format_ignores_only_explicitly_declared_preamble_rows() {
    let format = r#"version: 0
id: spreadsheet-with-preamble
formatVersion: 1.0.0
input: {accepts: [table-ir]}
layout:
  columns:
    - {id: date, index: 0, header: {text: Date}}
    - {id: amount, index: 1, header: {text: Amount}}
records:
  source: physicalRows
  group:
    ignoreWhen:
      - {column: date, matches: {regex: '^Report$'}}
      - {column: date, matches: {regex: '^Date$'}}
    startWhen: {column: date, matches: {regex: '^\d{4}-\d{2}-\d{2}$'}}
    continueWhile: {column: date, empty: true}
  fields:
    date: {select: {item: primary, column: date}, parse: text, required: true}
    amount: {select: {item: primary, column: amount}, parse: decimal, required: true}
output: {mode: records, schema: {file: output.json}}
"#;
    let mut registry = FormatRegistry::new();
    registry
        .register_yaml(format, Some(json!({"type": "array"})))
        .unwrap();
    let extract = |first: &str| {
        registry.extract_table(
            &["Date".into(), "Amount".into()],
            &TableInput {
                physical_rows: vec![
                    json!([first, null]).as_array().unwrap().clone(),
                    json!(["Date", "Amount"]).as_array().unwrap().clone(),
                    json!(["2026-10-30", 4.5]).as_array().unwrap().clone(),
                ],
            },
        )
    };

    let accepted = extract("Report").extraction.unwrap();
    assert_eq!(accepted.status, "accepted", "{:?}", accepted.diagnostics);
    assert_eq!(
        accepted.records,
        vec![json!({"date": "2026-10-30", "amount": 4.5})]
    );

    let rejected = extract("Unexpected").extraction.unwrap();
    assert_eq!(rejected.status, "rejected");
    assert!(rejected
        .diagnostics
        .iter()
        .any(|item| item.code == "UNMATCHED_PHYSICAL_ROW"));
}

#[test]
fn applies_optional_prohibited_and_minimum_score() {
    let scored = ICARD_FORMAT.replacen(
        "    - {text: Exch. rate}",
        "    - {text: Exch. rate}\n  optional:\n    - {text: Bonus, weight: 2}\n  prohibited:\n    - {text: Blocked}\n  minimumScore: 0.6",
        1,
    );
    let mut registry = FormatRegistry::new();
    registry.register_yaml(&scored, None).unwrap();

    let base = registry.resolve(&document(&["Statement", "Ordered via", "Exch. rate"]));
    assert_eq!(base.status, RegistryStatus::Matched);
    assert!(base.selected.unwrap().score >= 0.6);
    let blocked = registry.resolve(&document(&[
        "Statement",
        "Ordered via",
        "Exch. rate",
        "Bonus",
        "Blocked",
    ]));
    assert_eq!(blocked.status, RegistryStatus::UnknownFormat);
}

#[test]
fn preserves_selected_identity_when_output_validation_fails() {
    let mut registry = FormatRegistry::new();
    registry
        .register_yaml(
            MERIDIAN_FORMAT,
            Some(json!({
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["impossibleField"]
                }
            })),
        )
        .unwrap();
    let layout: LayoutDocument = serde_json::from_str(MERIDIAN_LAYOUT).unwrap();

    let result = registry.extract_layout(&layout);

    assert_eq!(result.resolution.status, RegistryStatus::Matched);
    assert_eq!(
        result.resolution.selected.as_ref().unwrap().id,
        "meridian-salary-account"
    );
    let extraction = result.extraction.unwrap();
    assert_eq!(extraction.status, "invalid_output");
    assert!(extraction
        .diagnostics
        .iter()
        .any(|item| item.code == "OUTPUT_SCHEMA_INVALID"));
}

#[test]
fn loads_and_validates_the_compiled_resource_registry() {
    let compiled = json!({
        "version": 1,
        "formats": [{
            "resourceId": "banking",
            "id": "meridian",
            "format": MERIDIAN_FORMAT,
            "outputSchema": serde_json::from_str::<Value>(MERIDIAN_SCHEMA).unwrap(),
            "digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "metadata": {
                "version": 1,
                "status": "active",
                "runtime": {"id": "datapath-extract", "version": "0.1.0"},
                "providers": [{"id": "fixture", "version": "1"}],
                "sourceFileSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "quality": {"minimumScore": 1.0}
            },
            "fixtures": [{
                "id": "meridian_golden",
                "input": serde_json::from_str::<Value>(MERIDIAN_LAYOUT).unwrap(),
                "expected": serde_json::from_str::<Value>(MERIDIAN_EXPECTED).unwrap()
            }]
        }]
    });

    let registry = FormatRegistry::from_compiled_json(&compiled.to_string()).unwrap();
    let layout: LayoutDocument = serde_json::from_str(MERIDIAN_LAYOUT).unwrap();
    assert_eq!(registry.resolve(&layout).status, RegistryStatus::Matched);

    let invalid = compiled.to_string().replace("version: 0", "version: 9");
    let diagnostics = FormatRegistry::from_compiled_json(&invalid).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_SCHEMA_INVALID"));

    let mut failed_fixture = compiled;
    failed_fixture["formats"][0]["fixtures"][0]["expected"] = json!([]);
    let diagnostics = FormatRegistry::from_compiled_json(&failed_fixture.to_string()).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_FIXTURE_MISMATCH"));

    let mut missing_fixture = failed_fixture;
    missing_fixture["formats"][0]["fixtures"] = json!([]);
    let diagnostics = FormatRegistry::from_compiled_json(&missing_fixture.to_string()).unwrap_err();
    assert!(diagnostics
        .iter()
        .any(|item| item.code == "FORMAT_REGISTRY_INVALID"));
}
