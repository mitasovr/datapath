use datapath_data_contracts::{transaction_fingerprint, TransactionFingerprintInput};

fn input() -> TransactionFingerprintInput<'static> {
    TransactionFingerprintInput {
        provider_id: "bank-a",
        subject_id: "roman",
        occurred_at: "2026-10-30T06:46:00+02:00",
        value: -2.0,
        currency: "EUR",
        merchant: Some(" CityGate   Sofia Transit "),
        description: Some("POS Payment"),
        details: None,
    }
}

#[test]
fn equivalent_source_formats_produce_the_same_fingerprint() {
    let first = input();
    let mut second = input();
    second.occurred_at = "2026-10-30T04:46:00Z";
    second.merchant = Some("citygate sofia transit");
    second.description = Some("  pos   payment ");

    assert_eq!(
        transaction_fingerprint(&first, 1).unwrap(),
        transaction_fingerprint(&second, 1).unwrap()
    );
}

#[test]
fn occurrence_ordinal_preserves_two_identical_real_payments() {
    let transaction = input();

    assert_ne!(
        transaction_fingerprint(&transaction, 1).unwrap(),
        transaction_fingerprint(&transaction, 2).unwrap()
    );
}

#[test]
fn provider_and_subject_are_deduplication_boundaries() {
    let original = input();
    let mut other_subject = input();
    other_subject.subject_id = "wife";
    let mut other_provider = input();
    other_provider.provider_id = "revolut";

    let key = transaction_fingerprint(&original, 1).unwrap();
    assert_ne!(key, transaction_fingerprint(&other_subject, 1).unwrap());
    assert_ne!(key, transaction_fingerprint(&other_provider, 1).unwrap());
}

#[test]
fn rejects_missing_identity_invalid_time_non_finite_value_and_zero_ordinal() {
    let mut transaction = input();
    transaction.provider_id = " ";
    assert!(transaction_fingerprint(&transaction, 1).is_err());

    transaction = input();
    transaction.occurred_at = "30.10.2026";
    assert!(transaction_fingerprint(&transaction, 1).is_err());

    transaction = input();
    transaction.value = f64::NAN;
    assert!(transaction_fingerprint(&transaction, 1).is_err());

    assert!(transaction_fingerprint(&input(), 0).is_err());
}
