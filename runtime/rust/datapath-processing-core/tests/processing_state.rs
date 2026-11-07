use datapath_processing_core::{DomainStage, FileQueue};
use rusqlite::Connection;
use serde_json::json;
use tempfile::TempDir;

#[test]
fn deduplicates_by_hash_and_context_but_keeps_independent_sources() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();

    let first = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "bank-a/roman",
            "upload-1",
            "statement.xls",
            "application/vnd.ms-excel",
            b"same bytes",
            1_000,
        )
        .unwrap();
    let repeated = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "bank-a/roman",
            "upload-1",
            "renamed.xls",
            "application/vnd.ms-excel",
            b"same bytes",
            1_100,
        )
        .unwrap();
    let other_subject = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "bank-a/anna",
            "upload-1",
            "statement.xls",
            "application/vnd.ms-excel",
            b"same bytes",
            1_200,
        )
        .unwrap();

    assert_eq!(first.id, repeated.id);
    assert_ne!(first.id, other_subject.id);
    assert_eq!(first.source_context, "bank-a/roman");
    assert_eq!(other_subject.source_context, "bank-a/anna");
    assert_eq!(queue.job_count().unwrap(), 2);
}

#[test]
fn enforces_domain_stage_transitions_without_changing_transport_state() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming_files",
            "bank-a/roman",
            "upload-1",
            "statement.xls",
            "application/vnd.ms-excel",
            b"bytes",
            1_000,
        )
        .unwrap();

    let extracting = queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            1_100,
        )
        .unwrap();
    assert_eq!(extracting.domain_stage, DomainStage::Extracting);
    assert_eq!(extracting.state, job.state);
    let error = queue
        .transition_domain_stage(&job.id, DomainStage::Pending, DomainStage::Completed, 1_200)
        .unwrap_err();
    assert_eq!(error.code(), "invalid_transition");
}

#[test]
fn persists_versioned_immutable_artifacts_across_reopen() {
    let root = TempDir::new().unwrap();
    let job_id = {
        let queue = FileQueue::new(root.path()).unwrap();
        let job = queue
            .adopt_bytes_in_context(
                "incoming_files",
                "bank-a/roman",
                "upload-1",
                "statement.xls",
                "application/vnd.ms-excel",
                b"bytes",
                1_000,
            )
            .unwrap();
        queue
            .put_artifact(
                &job.id,
                "extracted_dataset",
                "v1",
                &json!({"version": 1}),
                1_100,
            )
            .unwrap();
        job.id
    };

    let reopened = FileQueue::new(root.path()).unwrap();
    assert_eq!(
        reopened
            .get_artifact(&job_id, "extracted_dataset", "v1")
            .unwrap(),
        Some(json!({"version": 1}))
    );
    let conflict = reopened
        .put_artifact(
            &job_id,
            "extracted_dataset",
            "v1",
            &json!({"version": 2}),
            1_200,
        )
        .unwrap_err();
    assert_eq!(conflict.code(), "artifact_conflict");
}

#[test]
fn migrates_an_existing_queue_without_losing_jobs() {
    let root = TempDir::new().unwrap();
    let database = root.path().join("processing.sqlite");
    let connection = Connection::open(&database).unwrap();
    connection
        .execute_batch(
            "CREATE TABLE processing_jobs (
           id TEXT PRIMARY KEY NOT NULL,
           resource_id TEXT NOT NULL,
           relative_path TEXT NOT NULL UNIQUE,
           original_name TEXT NOT NULL,
           media_type TEXT NOT NULL,
           size_bytes INTEGER NOT NULL,
           sha256 TEXT NOT NULL,
           idempotency_key TEXT NOT NULL UNIQUE,
           state TEXT NOT NULL,
           attempt INTEGER NOT NULL DEFAULT 0,
           lease_owner TEXT,
           lease_expires_at INTEGER,
           last_error TEXT,
           created_at INTEGER NOT NULL,
           updated_at INTEGER NOT NULL
         );
         INSERT INTO processing_jobs VALUES (
           'legacy', 'incoming', 'resources/incoming/incoming/legacy.xls',
           'legacy.xls', 'application/vnd.ms-excel', 1, 'abc', 'legacy-key',
           'queued', 0, NULL, NULL, NULL, 1, 1
         );",
        )
        .unwrap();
    drop(connection);

    let queue = FileQueue::new(root.path()).unwrap();
    let job = queue.get("legacy").unwrap().unwrap();

    assert_eq!(job.domain_stage, DomainStage::Pending);
    assert_eq!(job.source_context, "");
    assert_eq!(job.import_context, "");
}
