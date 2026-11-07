use datapath_extract::{compile_format_yaml, LayoutDocument};
use serde_json::{json, Value};

const FORMAT: &str = r#"
version: 0
id: layout-transactions
formatVersion: 0.1.0
input:
  accepts: [pdf]
layout:
  columns:
    - {id: id, index: 0, header: {text: {anyOf: [Id, Identifier]}}}
    - {id: title, index: 1, header: {text: Title}}
    - {id: amount, index: 2, header: {text: Amount}}
  regions:
    transactions:
      below: {text: Amount}
      until: {text: End}
  physicalRows:
    source: transactions
    strategy: baseline-clusters
    tolerance: 0.5medianLineHeight
    maxLineHeight: 2medianLineHeight
records:
  source: physicalRows
  group:
    startWhen: {column: id, matches: {type: integer}}
    continueWhile: {column: id, empty: true}
  fields:
    id: {select: {item: primary, column: id}, parse: integer, required: true}
    title: {select: {item: primary, column: title}, parse: text, required: true}
    amount: {select: {item: primary, column: amount}, parse: decimal, required: true}
  unconsumed: {behavior: error}
output:
  mode: records
  schema: {inline: {type: array}}
accept:
  rejectOn: [error]
  minimumQuality: 1
  requireEvidenceForEveryValue: true
"#;

fn token(id: &str, page: u32, text: &str, bbox: [f64; 4]) -> Value {
    json!({
        "id": id,
        "source": "native",
        "provider": {"id": "fixture", "version": "1"},
        "kind": "token",
        "page": page,
        "bbox": bbox,
        "text": text
    })
}

fn layout_document() -> LayoutDocument {
    serde_json::from_value(json!({
        "version": 0,
        "source": {"kind": "pdf", "sha256": "fixture"},
        "pages": [
            {"number": 1, "width": 100, "height": 100},
            {"number": 2, "width": 100, "height": 100}
        ],
        "observations": [
            token("p1-id", 1, "Id", [0.15, 0.10, 0.25, 0.12]),
            token("p1-title", 1, "Title", [0.45, 0.10, 0.55, 0.12]),
            token("p1-amount", 1, "Amount", [0.75, 0.10, 0.85, 0.12]),
            token("p1-r1-id", 1, "1", [0.15, 0.20, 0.25, 0.22]),
            token("p1-r1-title", 1, "First", [0.45, 0.20, 0.55, 0.22]),
            token("p1-r1-amount", 1, "12.50", [0.75, 0.20, 0.85, 0.22]),
            token("p1-tall-noise", 1, "ignore", [0.45, 0.30, 0.55, 0.50]),
            token("p1-end", 1, "End", [0.45, 0.80, 0.55, 0.82]),
            token("p1-outside", 1, "outside", [0.45, 0.90, 0.55, 0.92]),
            token("p2-id", 2, "Identifier", [0.15, 0.10, 0.25, 0.12]),
            token("p2-title", 2, "Title", [0.45, 0.10, 0.55, 0.12]),
            token("p2-amount", 2, "Amount", [0.75, 0.10, 0.85, 0.12]),
            token("p2-r1-id", 2, "2", [0.15, 0.20, 0.25, 0.22]),
            token("p2-r1-title", 2, "Second", [0.45, 0.20, 0.55, 0.22]),
            token("p2-r1-amount", 2, "8.25", [0.75, 0.20, 0.85, 0.22]),
            token("p2-end", 2, "End", [0.45, 0.80, 0.55, 0.82])
        ],
        "tables": []
    }))
    .unwrap()
}

#[test]
fn materializes_multi_page_layout_and_extracts_records_with_provenance() {
    let format = compile_format_yaml(FORMAT).unwrap();

    let result = format.extract_layout(&layout_document());

    assert_eq!(result.status, "accepted");
    assert_eq!(
        result.records,
        vec![
            json!({"id": 1, "title": "First", "amount": 12.5}),
            json!({"id": 2, "title": "Second", "amount": 8.25})
        ]
    );
    let layout = result.layout.unwrap();
    assert_eq!(layout.physical_row_count, 2);
    assert!(layout.observation_ids.contains(&"p1-r1-title".into()));
    assert!(!layout.observation_ids.contains(&"p1-outside".into()));
    assert!(!layout.observation_ids.contains(&"p1-tall-noise".into()));
}

#[test]
fn rejects_a_page_with_a_partial_header_set() {
    let format = compile_format_yaml(FORMAT).unwrap();
    let mut document = layout_document();
    document.observations.retain(|item| item.id != "p2-title");

    let result = format.extract_layout(&document);

    assert_eq!(result.status, "rejected");
    assert!(result.records.is_empty());
    assert!(result
        .diagnostics
        .iter()
        .any(|item| item.code == "LAYOUT_HEADER_MISSING"));
}
