use datapath_extract::{parse_format_json, parse_format_yaml, InputKind, OutputSchema};

const GROUPED_ROWS: &str = include_str!("fixtures/grouped-rows.yaml");
const ICARD_MONTHLY_STATEMENT: &str = include_str!("fixtures/icard-monthly-statement.yaml");
const MERIDIAN_SALARY_ACCOUNT: &str = include_str!("fixtures/meridian-salary-account.yaml");

#[test]
fn loads_and_validates_the_golden_yaml_format() {
    let format = parse_format_yaml(GROUPED_ROWS).unwrap();

    assert_eq!(format.version, 0);
    assert_eq!(format.id, "grouped-transactions");
    assert_eq!(format.format_version, "0.1.0");
    assert_eq!(format.input.accepts, [InputKind::TableIr]);
    assert_eq!(
        format.output.schema,
        OutputSchema::File {
            file: "schema.json".into()
        }
    );
}

#[test]
fn loads_the_same_contract_from_json() {
    let value: serde_json::Value = serde_yaml::from_str(GROUPED_ROWS).unwrap();
    let format = parse_format_json(&serde_json::to_string(&value).unwrap()).unwrap();

    assert_eq!(format.id, "grouped-transactions");
    assert_eq!(format.format_version, "0.1.0");
}

#[test]
fn validates_the_existing_pdf_format_declarations() {
    for (source, id) in [
        (ICARD_MONTHLY_STATEMENT, "icard-monthly-statement"),
        (MERIDIAN_SALARY_ACCOUNT, "meridian-salary-account"),
    ] {
        let format = parse_format_yaml(source).unwrap();
        assert_eq!(format.id, id);
        assert_eq!(format.input.accepts, [InputKind::Pdf]);
    }
}

#[test]
fn rejects_unknown_versions_missing_sections_and_unknown_fields() {
    for (name, source, expected_path) in [
        (
            "unknown version",
            GROUPED_ROWS.replacen("version: 0", "version: 1", 1),
            "/version",
        ),
        (
            "missing output",
            GROUPED_ROWS.split("\noutput:\n").next().unwrap().to_owned(),
            "/output",
        ),
        (
            "unknown field",
            format!("{GROUPED_ROWS}\nunknownField: true\n"),
            "/unknownField",
        ),
    ] {
        let diagnostics = parse_format_yaml(&source).unwrap_err();
        assert!(
            diagnostics
                .iter()
                .any(|diagnostic| diagnostic.path == expected_path),
            "{name} diagnostics were {diagnostics:?}"
        );
        assert!(diagnostics
            .iter()
            .all(|diagnostic| diagnostic.code == "FORMAT_SCHEMA_INVALID"));
    }
}

#[test]
fn rejects_malformed_yaml_without_panicking() {
    let diagnostics = parse_format_yaml("version: [").unwrap_err();
    assert_eq!(diagnostics[0].code, "FORMAT_PARSE_INVALID");
    assert_eq!(diagnostics[0].path, "/");
}
