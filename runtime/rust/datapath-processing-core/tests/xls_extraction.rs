use datapath_processing_core::extract_workbook;
use serde_json::json;

const XLS_FIXTURE: &[u8] = include_bytes!("fixtures/biff-statement-source.xls");

#[test]
fn extracts_binary_biff_xls_through_the_common_workbook_api() {
    assert!(XLS_FIXTURE.starts_with(&[0xd0, 0xcf, 0x11, 0xe0]));

    let tables = extract_workbook(XLS_FIXTURE, 64 * 1024).unwrap();

    assert_eq!(tables.len(), 1);
    assert_eq!(tables[0].name, "biff-statement-source");
    assert_eq!(tables[0].origin, Some((0, 0)));
    assert_eq!(
        serde_json::to_value(&tables[0].rows).unwrap(),
        json!([
            ["Date", "Description", "Amount", "Posted"],
            [{"type":"dateTime", "serial":46315.0, "components":[2026,10,20,0,0,0,0]}, "Coffee", -4.5, "TRUE"],
            [{"type":"dateTime", "serial":46316.0, "components":[2026,10,21,0,0,0,0]}, "Salary", 2500, "FALSE"]
        ])
    );
}

#[test]
fn common_workbook_api_rejects_corrupt_and_oversized_input() {
    assert!(extract_workbook(b"not a workbook", 1024).is_err());
    assert!(extract_workbook(XLS_FIXTURE, XLS_FIXTURE.len() - 1).is_err());
}
