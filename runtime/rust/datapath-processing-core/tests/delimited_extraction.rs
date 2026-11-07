use datapath_processing_core::{
    extract_delimited, normalize_table, Delimiter, ExtractedTable, FieldEvent,
};
use uuid::Uuid;

#[test]
fn extracts_quoted_csv_with_bom_crlf_and_empty_cells() {
    let tables = extract_delimited(
        b"\xEF\xBB\xBFproduct,notes,amount\r\nMVP1,\"a,b and \"\"quoted\"\"\",12\r\nMVP2,,\r\n",
        Delimiter::Comma,
        1024,
    )
    .unwrap();

    assert_eq!(tables.len(), 1);
    assert_eq!(tables[0].columns, ["product", "notes", "amount"]);
    assert_eq!(
        tables[0].rows,
        [["MVP1", "a,b and \"quoted\"", "12"], ["MVP2", "", ""],]
    );
}

#[test]
fn extracts_tsv_and_preserves_ragged_cells_in_source_order() {
    let tables = extract_delimited(
        b"name\tvalue\nfirst\t1\nsecond\nthird\t3\textra\n",
        Delimiter::Tab,
        1024,
    )
    .unwrap();

    assert_eq!(tables[0].columns, ["name", "value", "column_3"]);
    assert_eq!(
        tables[0].rows,
        [
            ["first", "1", ""],
            ["second", "", ""],
            ["third", "3", "extra"],
        ]
    );
}

#[test]
fn rejects_malformed_binary_and_oversized_delimited_input() {
    assert!(extract_delimited(b"name\n\"unterminated", Delimiter::Comma, 1024).is_err());
    assert!(extract_delimited(b"name\n\xFF", Delimiter::Comma, 1024).is_err());
    assert!(extract_delimited(b"name\nvalue", Delimiter::Comma, 4).is_err());
}

#[test]
fn empty_or_header_only_input_has_no_data_table() {
    assert!(extract_delimited(b"", Delimiter::Comma, 1024)
        .unwrap()
        .is_empty());
    assert!(extract_delimited(b"name,value\n", Delimiter::Comma, 1024)
        .unwrap()
        .is_empty());
}

#[test]
fn normalizes_complete_field_entities_with_first_row_as_table_identity() {
    let table = ExtractedTable {
        name: None,
        columns: vec!["product".into(), "amount".into()],
        rows: vec![
            vec!["MVP1".into(), "12".into()],
            vec!["MVP2".into(), "".into()],
        ],
    };
    let row_one = Uuid::parse_str("11111111-1111-4111-8111-111111111111").unwrap();
    let row_two = Uuid::parse_str("22222222-2222-4222-8222-222222222222").unwrap();

    let events = normalize_table(&table, &[row_one, row_two]).unwrap();

    assert_eq!(
        events,
        vec![
            FieldEvent::new(row_one, row_one, "product", "MVP1"),
            FieldEvent::new(row_one, row_one, "amount", "12"),
            FieldEvent::new(row_one, row_two, "product", "MVP2"),
            FieldEvent::new(row_one, row_two, "amount", ""),
        ]
    );
    assert!(normalize_table(&table, &[row_one]).is_err());
}

#[test]
fn routes_delimited_files_through_dataset_extraction() {
    use datapath_processing_core::{extract_dataset, extract_file, FileDescriptor, ParsedFile};
    let csv = FileDescriptor {
        name: "statement.CSV",
        media_type: "text/csv; charset=utf-8",
    };
    let bytes = b"\xEF\xBB\xBFname,notes\r\nCafe,\"first, line\nsecond line\"\r\n";
    let dataset = extract_dataset(bytes, csv, 1024).unwrap();
    assert_eq!(
        dataset.tables[0].rows[0].cells[1].value,
        "first, line\nsecond line"
    );
    assert_eq!(dataset.source.original_name, "statement.CSV");
    let tsv = FileDescriptor {
        name: "statement.tsv",
        media_type: "application/octet-stream",
    };
    let ParsedFile::Spreadsheet(tables) =
        extract_file(b"name\tamount\r\nCafe\t12\r\n", tsv, 1024).unwrap()
    else {
        panic!("expected tabular data");
    };
    assert_eq!(tables[0].rows[0], ["Cafe", "12"]);
    let conflicting = FileDescriptor {
        name: "statement.csv",
        media_type: "text/tab-separated-values",
    };
    assert_eq!(
        extract_file(bytes, conflicting, 1024).unwrap_err().code(),
        "file_type_conflict"
    );
    assert!(extract_file(b"name\n\xFF", csv, 1024).is_err());
    assert_eq!(
        extract_file(bytes, csv, 4).unwrap_err().code(),
        "input_too_large"
    );
}
