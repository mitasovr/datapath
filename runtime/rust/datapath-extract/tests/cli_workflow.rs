use std::fs;
use std::process::Command;

use serde_json::Value;
use tempfile::TempDir;

const FORMAT: &str = r#"version: 0
id: simple-pdf
formatVersion: 1.0.0
input: {accepts: [pdf]}
layout:
  columns:
    - {id: id, index: 0, header: {text: Id}}
  physicalRows: {source: document, strategy: baseline-clusters, tolerance: 0.01}
records:
  source: physicalRows
  group:
    startWhen: {column: id, matches: {type: text}}
    continueWhile: {column: id, empty: true}
  fields:
    id: {select: {item: primary, column: id}, parse: text, required: true}
output: {mode: records, schema: {file: schema.json}, includeEvidence: true}
"#;

#[test]
fn rust_cli_supports_the_agent_authoring_workflow() {
    let root = TempDir::new().unwrap();
    let format = root.path().join("format.yaml");
    let schema = root.path().join("schema.json");
    let pdf = root.path().join("statement.pdf");
    let actual = root.path().join("actual.json");
    let expected = root.path().join("expected.json");
    let overlay = root.path().join("debug.svg");
    fs::write(&format, FORMAT).unwrap();
    fs::write(&schema, r#"{"type":"array","items":{"type":"object"}}"#).unwrap();
    fs::write(&pdf, native_text_pdf()).unwrap();

    command(&[
        "validate",
        format.to_str().unwrap(),
        schema.to_str().unwrap(),
    ]);
    let extracted = command(&[
        "extract",
        format.to_str().unwrap(),
        schema.to_str().unwrap(),
        pdf.to_str().unwrap(),
    ]);
    let layout = root.path().join("layout.json");
    fs::write(&layout, command(&["inspect", pdf.to_str().unwrap()])).unwrap();
    let from_layout = command(&[
        "extract-layout",
        format.to_str().unwrap(),
        schema.to_str().unwrap(),
        layout.to_str().unwrap(),
    ]);
    assert_eq!(from_layout, extracted);

    let extracted: Value = serde_json::from_slice(&extracted).unwrap();
    assert_eq!(extracted["status"], "accepted");
    fs::write(&actual, serde_json::to_vec(&extracted["records"]).unwrap()).unwrap();
    fs::write(
        &expected,
        serde_json::to_vec(&extracted["records"]).unwrap(),
    )
    .unwrap();
    command(&[
        "compare",
        actual.to_str().unwrap(),
        expected.to_str().unwrap(),
    ]);

    let explained = command(&[
        "explain",
        format.to_str().unwrap(),
        schema.to_str().unwrap(),
        pdf.to_str().unwrap(),
    ]);
    let explained: Value = serde_json::from_slice(&explained).unwrap();
    assert_eq!(explained["status"], "accepted");
    assert!(explained["evidenceCount"].as_u64().unwrap() > 0);

    command(&[
        "render-debug",
        pdf.to_str().unwrap(),
        overlay.to_str().unwrap(),
    ]);
    let svg = fs::read_to_string(overlay).unwrap();
    assert!(svg.contains("<svg"));
    assert!(!svg.contains("Id</text>"));
}

fn command(arguments: &[&str]) -> Vec<u8> {
    let output = Command::new(env!("CARGO_BIN_EXE_datapath-extract"))
        .args(arguments)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "command failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    output.stdout
}

fn native_text_pdf() -> Vec<u8> {
    let content = "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj 1 0 0 1 50 730 Tm (A1) Tj ET";
    let objects = [
        "<< /Type /Catalog /Pages 2 0 R >>".to_owned(),
        "<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 600 800] >>".to_owned(),
        "<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
            .to_owned(),
        format!(
            "<< /Length {} >>\nstream\n{}\nendstream",
            content.len(),
            content
        ),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".to_owned(),
    ];
    let mut bytes = b"%PDF-1.4\n".to_vec();
    let mut offsets = vec![0];
    for (index, object) in objects.iter().enumerate() {
        offsets.push(bytes.len());
        bytes.extend_from_slice(format!("{} 0 obj\n{}\nendobj\n", index + 1, object).as_bytes());
    }
    let xref = bytes.len();
    bytes.extend_from_slice(format!("xref\n0 {}\n", offsets.len()).as_bytes());
    bytes.extend_from_slice(b"0000000000 65535 f \n");
    for offset in offsets.iter().skip(1) {
        bytes.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    bytes.extend_from_slice(
        format!(
            "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n",
            offsets.len()
        )
        .as_bytes(),
    );
    bytes
}
