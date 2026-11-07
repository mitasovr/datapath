use datapath_data_contracts::{
    reconcile_transactions, TransactionCandidate, TransactionProvenance, TransactionV1,
};

fn transaction(
    provider: &str,
    subject: &str,
    description: &str,
    row: u64,
    source_unique_key: Option<&str>,
) -> TransactionV1 {
    TransactionV1 {
        contract: "transactions/v1".into(),
        id: format!("00000000-0000-4000-8000-{row:012}"),
        provenance: TransactionProvenance {
            source_file_sha256: format!("{row:064x}"),
            source_format_id: "statement-format".into(),
            source_format_version: "1".into(),
            source_table_id: "transactions".into(),
            source_row_index: row,
        },
        subject_id: subject.into(),
        provider_id: provider.into(),
        occurred_at: "2026-10-30T04:46:00Z".into(),
        value: -2.0,
        currency: "EUR".into(),
        unique_key: "adapter-placeholder".into(),
        source_unique_key: source_unique_key.map(str::to_owned),
        transaction_type: None,
        description: Some(description.into()),
        details: None,
        merchant: Some(description.into()),
        account_hint: None,
        card_hint: None,
    }
}

fn candidate(batch: &str, transaction: TransactionV1) -> TransactionCandidate {
    TransactionCandidate {
        source_batch_id: batch.into(),
        transaction,
    }
}

#[test]
fn overlapping_statements_collapse_and_prefer_source_identity_evidence() {
    let rows = vec![
        candidate(
            "format-with-id",
            transaction("bank-a", "roman", "Coffee", 1, Some("BANK-1")),
        ),
        candidate(
            "format-with-id",
            transaction("bank-a", "roman", "Taxi", 2, Some("BANK-2")),
        ),
        candidate(
            "format-without-id",
            transaction("bank-a", "roman", "Coffee", 3, None),
        ),
    ];

    let reconciled = reconcile_transactions(rows).unwrap();

    assert_eq!(reconciled.len(), 2);
    let coffee = reconciled
        .iter()
        .find(|row| row.merchant.as_deref() == Some("Coffee"))
        .unwrap();
    assert_eq!(coffee.source_unique_key.as_deref(), Some("BANK-1"));
    assert!(coffee.unique_key.starts_with("txfp:v1:"));
}

#[test]
fn identical_real_payments_keep_the_same_multiplicity_across_formats() {
    let rows = vec![
        candidate("format-a", transaction("bank-a", "roman", "Metro", 1, None)),
        candidate("format-a", transaction("bank-a", "roman", "Metro", 2, None)),
        candidate(
            "format-b",
            transaction("bank-a", "roman", "Metro", 3, Some("M-1")),
        ),
        candidate(
            "format-b",
            transaction("bank-a", "roman", "Metro", 4, Some("M-2")),
        ),
    ];

    let reconciled = reconcile_transactions(rows).unwrap();

    assert_eq!(reconciled.len(), 2);
    assert_ne!(reconciled[0].unique_key, reconciled[1].unique_key);
    assert_eq!(
        reconciled
            .iter()
            .filter_map(|row| row.source_unique_key.as_deref())
            .collect::<Vec<_>>(),
        vec!["M-1", "M-2"]
    );
}

#[test]
fn different_providers_and_subjects_never_collapse() {
    let rows = vec![
        candidate("a", transaction("bank-a", "roman", "Coffee", 1, None)),
        candidate("b", transaction("bank-a", "wife", "Coffee", 2, None)),
        candidate("c", transaction("revolut", "roman", "Coffee", 3, None)),
    ];

    assert_eq!(reconcile_transactions(rows).unwrap().len(), 3);
}

#[test]
fn reconciliation_is_deterministic_when_input_order_changes() {
    let first = candidate(
        "format-a",
        transaction("bank-a", "roman", "Coffee", 1, None),
    );
    let second = candidate(
        "format-b",
        transaction("bank-a", "roman", "Coffee", 2, Some("BANK-1")),
    );

    assert_eq!(
        reconcile_transactions(vec![first.clone(), second.clone()]).unwrap(),
        reconcile_transactions(vec![second, first]).unwrap()
    );
}

#[test]
fn rejects_empty_batch_identity_and_invalid_transaction_fields() {
    let invalid_batch = candidate("", transaction("bank-a", "roman", "Coffee", 1, None));
    assert!(reconcile_transactions(vec![invalid_batch]).is_err());

    let mut invalid_transaction = transaction("bank-a", "roman", "Coffee", 1, None);
    invalid_transaction.occurred_at = "not-a-time".into();
    assert!(reconcile_transactions(vec![candidate("a", invalid_transaction)]).is_err());
}

#[test]
fn projected_statements_preserve_rich_rows_and_distinct_bank_ids() {
    let row = |description: &str, index, id, details: Option<&str>| {
        let mut row = transaction("bank-a", "roman", description, index, id);
        row.transaction_type = Some("POS Payment".into());
        row.details = details.map(str::to_owned);
        row
    };
    let rows = vec![
        candidate(
            "rich-a",
            row("Full description", 1, Some("REF-1"), Some("detail one")),
        ),
        candidate(
            "rich-b",
            row("Full description", 2, Some("REF-2"), Some("detail two")),
        ),
        candidate("pdf", row("Short description", 3, None, None)),
        candidate("pdf", row("Short description", 4, None, None)),
        candidate(
            "xls",
            row("Richer row without ID", 5, None, Some("detail three")),
        ),
    ];
    let reconciled =
        datapath_data_contracts::reconcile_transactions_with_type_anchor(rows, |_| true).unwrap();
    assert_eq!(reconciled.len(), 2);
    assert!(reconciled.iter().all(|row| row.details.is_some()));
    assert_eq!(
        reconciled
            .iter()
            .filter(|row| row.source_unique_key.is_some())
            .count(),
        2
    );
}

#[test]
fn projected_rows_without_bank_id_prefer_details() {
    let mut rich = transaction("bank-a", "roman", "Long description", 9, None);
    rich.details = Some("Additional XLS fields".into());
    rich.transaction_type = Some("POS Payment".into());
    let mut thin = transaction("bank-a", "roman", "Short description", 1, None);
    thin.transaction_type = Some("POS  Payment".into());
    let rows = datapath_data_contracts::reconcile_transactions_with_type_anchor(
        vec![candidate("xls", rich), candidate("pdf", thin)],
        |_| true,
    )
    .unwrap();
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].details.as_deref(), Some("Additional XLS fields"));
}
