use datapath_extract::{compile_format_yaml, extract_native_pdf};
use serde_json::json;

const FORMAT: &str = r#"
version: 0
id: native-pdf-table
formatVersion: 0.1.0
input: {accepts: [pdf]}
layout:
  columns:
    - {id: id, index: 0, header: {text: Id}}
    - {id: title, index: 1, header: {text: Title}}
    - {id: amount, index: 2, header: {text: Amount}}
  regions:
    transactions: {below: {text: Amount}}
  physicalRows:
    source: transactions
    strategy: baseline-clusters
    tolerance: 0.5medianLineHeight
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
output: {mode: records, schema: {inline: {type: array}}}
accept: {rejectOn: [error], minimumQuality: 1, requireEvidenceForEveryValue: true}
"#;

fn native_text_pdf() -> Vec<u8> {
    native_text_pdf_with_options(false, "")
}

fn native_text_pdf_with_options(with_map: bool, prefix: &str) -> Vec<u8> {
    native_text_pdf_with_fragments(with_map, prefix, false)
}

fn native_text_pdf_with_fragments(with_map: bool, prefix: &str, fragments: bool) -> Vec<u8> {
    native_text_pdf_fixture(with_map, prefix, fragments, "")
}

fn native_text_pdf_fixture(
    with_map: bool,
    prefix: &str,
    fragments: bool,
    font_encoding: &str,
) -> Vec<u8> {
    let content = concat!(
        "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj 150 0 Td (Title) Tj 150 0 Td (Amount) Tj ",
        "1 0 0 1 50 700 Tm (1) Tj 150 0 Td (Coffee) Tj 150 0 Td (4.20) Tj () Tj ET"
    );
    let content = if with_map {
        content.replace("(Coffee)", "(C)")
    } else {
        content.to_owned()
    };
    let content = if fragments {
        content.replace("(Title) Tj", "[(Ti) -10 (tle)] TJ")
    } else {
        content
    };
    let content = format!("{prefix}{content}");
    let mut objects = vec![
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
    if with_map {
        let cmap = "/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
1 beginbfchar
<43> <0411>
endbfchar
endcmap
CMapName currentdict /CMap defineresource pop
end
end";
        objects[4] = format!(
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R {font_encoding} >>"
        );
        objects.push(format!(
            "<< /Length {} >>
stream
{}
endstream",
            cmap.len(),
            cmap
        ));
    }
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

#[test]
fn extracts_native_tokens_and_runs_the_layout_pipeline() {
    let bytes = native_text_pdf();

    let document = extract_native_pdf(&bytes, Some("statement.pdf")).unwrap();

    assert_eq!(document.version, 0);
    assert_eq!(document.pages.len(), 1);
    assert_eq!(document.pages[0].width, 600.0);
    assert_eq!(document.pages[0].height, 800.0);
    assert_eq!(document.source["kind"], "pdf");
    assert_eq!(document.source["name"], "statement.pdf");
    assert_eq!(document.source["sha256"].as_str().unwrap().len(), 64);
    assert_eq!(document.observations.len(), 7);
    assert_eq!(document.observations[0].id, "native-p1-t1");
    assert_eq!(document.observations[5].text.as_deref(), Some("4.20"));
    assert_eq!(document.observations[6].text.as_deref(), Some(""));
    assert!(document
        .observations
        .iter()
        .flat_map(|item| item.bbox)
        .all(|coordinate| (0.0..=1.0).contains(&coordinate)));

    let result = compile_format_yaml(FORMAT)
        .unwrap()
        .extract_layout(&document);
    assert_eq!(result.status, "accepted");
    assert_eq!(
        result.records,
        vec![json!({"id": 1, "title": "Coffee", "amount": 4.2})]
    );
}

#[test]
fn rejects_corrupt_pdf_bytes_without_panicking() {
    let error = extract_native_pdf(b"not a pdf", None).unwrap_err();

    assert_eq!(error.code(), "PDF_INVALID");
}

#[test]
fn decodes_pdf_text_with_the_selected_font_unicode_map() {
    let document = extract_native_pdf(&native_text_pdf_with_options(true, ""), None).unwrap();
    assert!(document
        .observations
        .iter()
        .any(|o| o.text.as_deref() == Some("Б")));
}

#[test]
fn prefers_to_unicode_for_a_font_with_an_explicit_encoding() {
    let bytes = native_text_pdf_fixture(
        true,
        "",
        false,
        "/Encoding << /BaseEncoding /MacRomanEncoding /Differences [67 /uni0411] >>",
    );
    let document = extract_native_pdf(&bytes, None).unwrap();

    assert_eq!(document.observations[4].text.as_deref(), Some("Б"));
}

#[test]
fn positions_pdf_tokens_after_graphics_transform() {
    let document = extract_native_pdf(
        &native_text_pdf_with_options(false, "0.5 0 0 0.5 100 200 cm "),
        None,
    )
    .unwrap();
    let bbox = document.observations[0].bbox;
    assert!((bbox[0] - 125.0 / 600.0).abs() < 1e-8);
    assert!((bbox[1] - (800.0 - 581.0) / 800.0).abs() < 1e-8);
}

#[test]
fn keeps_fragments_of_a_pdf_text_array_together() {
    let document =
        extract_native_pdf(&native_text_pdf_with_fragments(false, "", true), None).unwrap();
    assert!(document
        .observations
        .iter()
        .any(|o| o.text.as_deref() == Some("Title")));
}
