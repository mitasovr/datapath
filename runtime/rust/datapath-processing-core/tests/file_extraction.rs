use datapath_processing_core::{extract_file, FileDescriptor, ParsedFile};

fn native_text_pdf() -> Vec<u8> {
    let content = "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj 150 0 Td (Title) Tj ET";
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

#[test]
fn dispatches_pdf_to_the_shared_rust_extractor() {
    let bytes = native_text_pdf();

    let parsed = extract_file(
        &bytes,
        FileDescriptor {
            name: "statement.pdf",
            media_type: "application/pdf",
        },
        20 * 1024 * 1024,
    )
    .unwrap();

    let ParsedFile::Pdf(document) = parsed else {
        panic!("expected PDF layout");
    };
    assert_eq!(document.source["name"], "statement.pdf");
    assert_eq!(document.pages.len(), 1);
    assert_eq!(document.observations.len(), 2);
    let serialized = serde_json::to_value(&document).unwrap();
    let round_trip = serde_json::from_value(serialized).unwrap();
    assert_eq!(document, round_trip);
}

#[test]
fn reports_stable_errors_for_invalid_and_unknown_files() {
    let invalid = extract_file(
        b"not a pdf",
        FileDescriptor {
            name: "broken.pdf",
            media_type: "application/pdf",
        },
        1024,
    )
    .unwrap_err();
    assert_eq!(invalid.code(), "pdf_invalid");

    let unknown = extract_file(
        b"data",
        FileDescriptor {
            name: "data.bin",
            media_type: "application/octet-stream",
        },
        1024,
    )
    .unwrap_err();
    assert_eq!(unknown.code(), "unsupported_input");
}

#[test]
fn refuses_conflicting_workbook_and_pdf_descriptors_before_parsing() {
    let error = extract_file(
        b"unread",
        FileDescriptor {
            name: "document.xlsx",
            media_type: "application/pdf",
        },
        1024,
    )
    .unwrap_err();
    assert_eq!(error.code(), "file_type_conflict");
}
