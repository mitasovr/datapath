use datapath_processing_core::extract_workbook;
use serde_json::json;

const XLS_FIXTURE: &[u8] = include_bytes!("fixtures/biff-statement-source.xls");

#[test]
fn extracts_binary_biff_xls_through_the_common_workbook_api() {
    assert!(XLS_FIXTURE.starts_with(&[0xd0, 0xcf, 0x11, 0xe0]));

    let tables = extract_workbook(XLS_FIXTURE, 64 * 1024).unwrap();

    assert_eq!(tables.len(), 1);
    assert_eq!(tables[0].name.as_deref(), Some("biff-statement-source"));
    assert_eq!(
        tables[0].columns,
        ["Date", "Description", "Amount", "Posted"]
    );
    assert_eq!(tables[0].rows.len(), 2);
    assert_eq!(
        tables[0].rows[0],
        json!(["2026-10-20", "Coffee", -4.5, "TRUE"])
            .as_array()
            .unwrap()
            .clone()
    );
    assert_eq!(
        tables[0].rows[1],
        json!(["2026-10-21", "Salary", 2500, "FALSE"])
            .as_array()
            .unwrap()
            .clone()
    );
}

#[test]
fn common_workbook_api_rejects_corrupt_and_oversized_input() {
    assert!(extract_workbook(b"not a workbook", 1024).is_err());
    assert!(extract_workbook(XLS_FIXTURE, XLS_FIXTURE.len() - 1).is_err());
}
