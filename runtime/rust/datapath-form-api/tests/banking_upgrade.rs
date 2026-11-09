use datapath_data_contracts::{
    ContractMappingRegistry, StableContractRegistry, TRANSACTION_V1_SCHEMA,
};
use datapath_form_api::{
    load_contract_assertion_registry, ContractPipelineRegistries, RegistryDataType, RegistryStorage,
};
use rusqlite::Connection;
use serde_json::{json, Value};
use std::{collections::HashMap, fs, path::PathBuf};

const IMPORT: &str = "11111111-1111-4111-8111-111111111111";
const LOCAL_TIME: &str = "15.07.2026 12:34";

#[test]
fn migrates_populated_banking_database_once_and_rolls_back_failed_commit() {
    let root = tempfile::tempdir().unwrap();
    let resource = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../../examples/ui-vega/.datapath/resources/banking");
    let read = |file: &str| fs::read_to_string(resource.join(file)).unwrap();
    fs::create_dir(root.path().join("banking")).unwrap();
    let db = Connection::open(root.path().join("banking/banking.sqlite")).unwrap();
    db.execute_batch(
        "CREATE TABLE bank_statement_imports (
            uuid TEXT, statement_times TEXT, statement_timezone TEXT,
            subject_id TEXT, provider_id TEXT, source_instance_id TEXT, tables TEXT
         );
         CREATE TABLE bank_source_instances (provider_id TEXT, statement_timezone TEXT);
         INSERT INTO bank_source_instances VALUES ('icard', NULL), ('other', NULL);
         CREATE TABLE bank_import_migrations (id TEXT PRIMARY KEY);",
    )
    .unwrap();
    for (view, file) in [
        ("bank_statement_sofia_times", "bank-statement-sofia-times"),
        (
            "bulgarian_statement_transactions_v1",
            "bulgarian-statement-transactions-v1",
        ),
        (
            "bank_delimited_transactions_v1",
            "bank_delimited_transactions",
        ),
    ] {
        db.execute_batch(&format!(
            "CREATE VIEW {view} AS {}",
            read(&format!("storage/{file}.sql"))
        ))
        .unwrap();
    }
    let rows = json!([{
        "occurredAt": LOCAL_TIME, "transactionType": "POS Payment",
        "description": "Synthetic shop", "details": "Synthetic reference",
        "debit": 4.5, "debitCurrency": "EUR",
        "_datapath": {"sourceFileSha256": "a".repeat(64), "sourceTableId": "table_0",
                      "physicalRowIndex": 1}
    }]);
    let old_times = json!({LOCAL_TIME: "2026-07-15T10:34:00Z"}).to_string();
    db.execute(
        "INSERT INTO bank_statement_imports VALUES (?1, ?2, NULL, 'owner', 'icard', 'source', ?3)",
        (IMPORT, old_times, rows.to_string()),
    )
    .unwrap();

    let mappings: Vec<Value> = [
        "bulgarian-statement-transactions",
        "icard_web_history_pdf",
        "icard_mobile_monthly_pdf",
        "bank_delimited_transactions",
    ]
    .iter()
    .map(|file| {
        let mut mapping: Value =
            serde_json::from_str(&read(&format!("mappings/{file}.json"))).unwrap();
        mapping["resourceId"] = json!("banking");
        mapping
    })
    .collect();
    let assertions = root.path().join("assertions.json");
    fs::write(&assertions, json!({"version": 1, "sets": [{
        "resourceId": "banking", "id": "bank_delimited_transactions_v1",
        "declaration": serde_json::from_str::<Value>(&read("assertions/bank_delimited_transactions.json")).unwrap(),
    }]}).to_string()).unwrap();
    let pipeline = ContractPipelineRegistries::new(
        ContractMappingRegistry::from_value(json!({"version": 1, "mappings": mappings})).unwrap(),
        StableContractRegistry::from_value(json!({"version": 1, "contracts": [{
            "id": "transactions", "version": "v1",
            "schema": serde_json::from_str::<Value>(TRANSACTION_V1_SCHEMA).unwrap(),
        }]}))
        .unwrap(),
        load_contract_assertion_registry(assertions).unwrap(),
    )
    .with_storage(
        root.path(),
        &HashMap::from([(
            "bank_statement_import".into(),
            RegistryDataType {
                resource_id: "banking".into(),
                type_name: "bank_statement_import".into(),
                table: "bank_statement_imports".into(),
                write_check: None,
                source_instance: None,
                schema: json!({}),
                storage: RegistryStorage {
                    driver: "sqlite".into(),
                    path: "banking.sqlite".into(),
                    views: vec![],
                },
            },
        )]),
    )
    .unwrap();
    pipeline
        .rebuild_transaction_history("banking:bank_delimited_transactions:1", &[IMPORT.into()])
        .unwrap();

    let snapshot = || {
        db.query_row(
            "SELECT json_array(
                (SELECT json_group_array(json_array(uuid, statement_times, statement_timezone, tables)) FROM bank_statement_imports),
                (SELECT json_group_array(json_array(provider_id, statement_timezone)) FROM bank_source_instances),
                (SELECT json_group_array(rows_json) FROM transaction_publication_inputs),
                (SELECT json_group_array(payload_json) FROM published_transactions),
                (SELECT count(*) FROM bank_import_migrations)
            )",
            [], |row| row.get::<_, String>(0),
        ).unwrap()
    };
    let published = || {
        db.query_row("SELECT occurred_at, json_extract(payload_json, '$.id'), value, currency FROM published_transactions",
            [], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?,
                          row.get::<_, f64>(2)?, row.get::<_, String>(3)?))).unwrap()
    };
    let before = snapshot();
    assert_eq!(
        published(),
        (
            "2026-07-15T10:34:00Z".into(),
            IMPORT.into(),
            -4.5,
            "EUR".into()
        )
    );
    db.execute_batch(
        "CREATE TRIGGER fail_migration BEFORE INSERT ON bank_import_migrations
        BEGIN SELECT RAISE(ABORT, 'injected commit failure'); END;",
    )
    .unwrap();
    let error = pipeline.migrate_banking_statement_timezones().unwrap_err();
    assert!(error.contains("injected commit failure"), "{error}");
    assert_eq!(snapshot(), before);
    db.execute_batch("DROP TRIGGER fail_migration").unwrap();
    pipeline.migrate_banking_statement_timezones().unwrap();
    assert_eq!(
        published(),
        (
            "2026-07-15T09:34:00Z".into(),
            IMPORT.into(),
            -4.5,
            "EUR".into()
        )
    );
    let after = snapshot();
    assert_ne!(after, before);
    pipeline.migrate_banking_statement_timezones().unwrap();
    assert_eq!(snapshot(), after);
}
