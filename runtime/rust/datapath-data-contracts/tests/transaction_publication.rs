use datapath_data_contracts::{
    ensure_transaction_publication_schema, publish_transactions_sqlite, MappingRevision,
    SqlAssertionSet, StableContractRegistry, TransactionProvenance, TransactionV1,
    TRANSACTION_V1_SCHEMA,
};
use rusqlite::Connection;
use serde_json::json;

fn database() -> Connection {
    let connection = Connection::open_in_memory().unwrap();
    connection
        .execute_batch(
            "CREATE TABLE mapping_revisions (
               revision_id TEXT PRIMARY KEY,
               source_format_id TEXT NOT NULL,
               source_format_version TEXT NOT NULL,
               declaration_json TEXT NOT NULL
             );
             CREATE TABLE published_transactions (
               provider_id TEXT NOT NULL,
               subject_id TEXT NOT NULL,
               unique_key TEXT NOT NULL,
               occurred_at TEXT NOT NULL,
               value REAL NOT NULL,
               currency TEXT NOT NULL,
               merchant TEXT,
               payload_json TEXT NOT NULL,
               PRIMARY KEY (provider_id, subject_id, unique_key)
             );",
        )
        .unwrap();
    connection
}

#[test]
fn initializes_transaction_publication_storage_idempotently() {
    let connection = Connection::open_in_memory().unwrap();

    ensure_transaction_publication_schema(&connection).unwrap();
    ensure_transaction_publication_schema(&connection).unwrap();

    let tables: i64 = connection.query_row(
        "select count(*) from sqlite_master where type = 'table' and name in ('mapping_revisions', 'published_transactions')",
        [],
        |row| row.get(0),
    ).unwrap();
    assert_eq!(tables, 2);
}

fn contracts() -> StableContractRegistry {
    StableContractRegistry::from_value(json!({
        "version": 1,
        "contracts": [{
            "id": "transactions",
            "version": "v1",
            "schema": serde_json::from_str::<serde_json::Value>(TRANSACTION_V1_SCHEMA).unwrap()
        }]
    }))
    .unwrap()
}

fn assertions(require_merchant: bool) -> SqlAssertionSet {
    let mut assertions = vec![
        json!({"id": "unique_key_present", "type": "non_null", "column": "unique_key"}),
        json!({"id": "unique_per_subject", "type": "unique", "columns": ["unique_key"], "scope": ["provider_id", "subject_id"]}),
    ];
    if require_merchant {
        assertions
            .push(json!({"id": "merchant_present", "type": "non_null", "column": "merchant"}));
    }
    SqlAssertionSet::from_value(json!({
        "version": 1,
        "dialect": "sqlite",
        "view": "published_transactions",
        "assertions": assertions
    }))
    .unwrap()
}

fn transaction(unique_key: &str, merchant: Option<&str>) -> TransactionV1 {
    TransactionV1 {
        contract: "transactions/v1".into(),
        id: "11111111-1111-4111-8111-111111111111".into(),
        provenance: TransactionProvenance {
            source_file_sha256: "a".repeat(64),
            source_format_id: "bank-a".into(),
            source_format_version: "1".into(),
            source_table_id: "transactions".into(),
            source_row_index: 0,
        },
        subject_id: "roman".into(),
        provider_id: "bank-a".into(),
        occurred_at: "2026-10-30T04:46:00Z".into(),
        value: -2.0,
        currency: "EUR".into(),
        unique_key: unique_key.into(),
        source_unique_key: None,
        transaction_type: None,
        description: Some("POS Payment".into()),
        details: None,
        merchant: merchant.map(str::to_owned),
        account_hint: None,
        card_hint: None,
    }
}

fn revision() -> MappingRevision {
    MappingRevision {
        revision_id: "bank-a-v1".into(),
        source_format_id: "bank-a".into(),
        source_format_version: "1".into(),
        declaration: json!({"view": "bank_a_transactions_v1"}),
    }
}

#[test]
fn publishes_revision_and_rows_atomically_and_is_idempotent() {
    let mut connection = database();
    let rows = vec![
        transaction("key-1", Some("Coffee")),
        transaction("key-2", Some("Taxi")),
    ];

    let first = publish_transactions_sqlite(
        &mut connection,
        &revision(),
        &rows,
        &contracts(),
        &assertions(false),
    )
    .unwrap();
    let repeated = publish_transactions_sqlite(
        &mut connection,
        &revision(),
        &rows,
        &contracts(),
        &assertions(false),
    )
    .unwrap();

    assert_eq!(first.inserted_rows, 2);
    assert_eq!(repeated.inserted_rows, 0);
    let revision_count: i64 = connection
        .query_row("select count(*) from mapping_revisions", [], |row| {
            row.get(0)
        })
        .unwrap();
    let transaction_count: i64 = connection
        .query_row("select count(*) from published_transactions", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!((revision_count, transaction_count), (1, 2));
}

#[test]
fn assertion_failure_rolls_back_revision_and_every_row() {
    let mut connection = database();
    let error = publish_transactions_sqlite(
        &mut connection,
        &revision(),
        &[transaction("key-1", None)],
        &contracts(),
        &assertions(true),
    )
    .unwrap_err();

    assert_eq!(error.code(), "assertion_failed");
    let revision_count: i64 = connection
        .query_row("select count(*) from mapping_revisions", [], |row| {
            row.get(0)
        })
        .unwrap();
    let transaction_count: i64 = connection
        .query_row("select count(*) from published_transactions", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!((revision_count, transaction_count), (0, 0));
}

#[test]
fn conflicting_replay_is_rejected_without_changing_existing_data() {
    let mut connection = database();
    let original = transaction("key-1", Some("Coffee"));
    publish_transactions_sqlite(
        &mut connection,
        &revision(),
        &[original],
        &contracts(),
        &assertions(false),
    )
    .unwrap();
    let mut conflicting = transaction("key-1", Some("Different merchant"));
    conflicting.id = "22222222-2222-4222-8222-222222222222".into();

    let error = publish_transactions_sqlite(
        &mut connection,
        &revision(),
        &[conflicting],
        &contracts(),
        &assertions(false),
    )
    .unwrap_err();

    assert_eq!(error.code(), "publication_conflict");
    let merchant: String = connection
        .query_row("select merchant from published_transactions", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(merchant, "Coffee");
}
