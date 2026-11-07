use std::fs;
use std::path::Path;

use datapath_processing_core::{AdoptRequest, FileQueue, JobState};
use rusqlite::Connection;
use serde_json::json;
use tempfile::TempDir;

fn source(root: &TempDir, name: &str, contents: &[u8]) -> std::path::PathBuf {
    let path = root.path().join(name);
    fs::write(&path, contents).unwrap();
    path
}

fn request<'a>(source_path: &'a Path, key: &'a str) -> AdoptRequest<'a> {
    AdoptRequest {
        resource_id: "incoming",
        source_path,
        original_name: "receipt.pdf",
        media_type: "application/pdf",
        idempotency_key: key,
        now_ms: 1_000,
    }
}

#[test]
fn atomically_adopts_a_file_and_creates_a_queued_job() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt bytes");
    let queue = FileQueue::new(root.path().join("store")).unwrap();

    let job = queue.adopt(request(&input, "delivery-1")).unwrap();

    assert_eq!(job.state, JobState::Queued);
    assert_eq!(job.original_name, "receipt.pdf");
    assert_eq!(job.media_type, "application/pdf");
    assert_eq!(job.size_bytes, 13);
    assert_eq!(job.sha256.len(), 64);
    assert_eq!(
        fs::read(queue.root().join(&job.relative_path)).unwrap(),
        b"receipt bytes"
    );
    assert_eq!(queue.job_count().unwrap(), 1);
    assert_eq!(
        fs::read_dir(queue.root().join("resources/incoming/incoming"))
            .unwrap()
            .count(),
        1
    );
}

#[test]
fn adopts_uploaded_bytes_idempotently_by_content_hash() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path().join("store")).unwrap();

    let first = queue
        .adopt_bytes(
            "incoming_files",
            "statement.pdf",
            "application/pdf",
            b"pdf",
            1_000,
        )
        .unwrap();
    let repeated = queue
        .adopt_bytes(
            "incoming_files",
            "renamed.pdf",
            "application/pdf",
            b"pdf",
            1_100,
        )
        .unwrap();

    assert_eq!(first.id, repeated.id);
    assert_eq!(first.sha256, repeated.sha256);
    assert_eq!(queue.job_count().unwrap(), 1);
    assert_eq!(
        std::fs::read(queue.root().join(first.relative_path)).unwrap(),
        b"pdf"
    );
    let analyzed = queue
        .record_analysis(&first.id, &json!({"resolution": "unknown_format"}), 1_200)
        .unwrap();
    assert_eq!(
        analyzed.analysis,
        Some(json!({"resolution": "unknown_format"}))
    );
}

#[test]
fn duplicate_idempotency_key_returns_the_original_job_without_copying() {
    let root = TempDir::new().unwrap();
    let first_input = source(&root, "first.pdf", b"first");
    let second_input = source(&root, "second.pdf", b"different");
    let queue = FileQueue::new(root.path().join("store")).unwrap();

    let first = queue.adopt(request(&first_input, "same-delivery")).unwrap();
    let duplicate = queue
        .adopt(request(&second_input, "same-delivery"))
        .unwrap();

    assert_eq!(duplicate.id, first.id);
    assert_eq!(queue.job_count().unwrap(), 1);
    assert_eq!(
        fs::read(queue.root().join(first.relative_path)).unwrap(),
        b"first"
    );
}

#[test]
fn only_one_worker_can_claim_a_job() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let queue = FileQueue::new(root.path().join("store")).unwrap();
    let adopted = queue.adopt(request(&input, "claim-once")).unwrap();

    let claimed = queue.claim_next("worker-a", 2_000, 500).unwrap().unwrap();

    assert_eq!(claimed.id, adopted.id);
    assert_eq!(claimed.state, JobState::Running);
    assert_eq!(claimed.attempt, 1);
    assert!(queue.claim_next("worker-b", 2_000, 500).unwrap().is_none());
}

#[test]
fn coordinates_two_process_connections_with_wal_and_a_bounded_busy_timeout() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let store = root.path().join("store");
    let first = FileQueue::new(&store).unwrap();
    let second = FileQueue::new(&store).unwrap();
    first.adopt(request(&input, "shared-processes")).unwrap();

    let database = Connection::open(store.join("processing.sqlite")).unwrap();
    let journal_mode: String = database
        .query_row("PRAGMA journal_mode", [], |row| row.get(0))
        .unwrap();
    let busy_timeout: u64 = database
        .query_row("PRAGMA busy_timeout", [], |row| row.get(0))
        .unwrap();
    assert_eq!(journal_mode, "wal");
    assert!((1_000..=5_000).contains(&busy_timeout));

    assert!(first.claim_next("app", 2_000, 500).unwrap().is_some());
    assert!(second
        .claim_next("extension", 2_000, 500)
        .unwrap()
        .is_none());
}

#[test]
fn enforces_transitions_and_worker_ownership() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let queue = FileQueue::new(root.path().join("store")).unwrap();
    let adopted = queue.adopt(request(&input, "transitions")).unwrap();

    let error = queue.complete(&adopted.id, "worker-a", 2_000).unwrap_err();
    assert_eq!(error.code(), "invalid_transition");
    queue.claim_next("worker-a", 2_000, 500).unwrap().unwrap();
    let error = queue.complete(&adopted.id, "worker-b", 2_100).unwrap_err();
    assert_eq!(error.code(), "invalid_transition");
    let completed = queue.complete(&adopted.id, "worker-a", 2_100).unwrap();
    assert_eq!(completed.state, JobState::Completed);
    assert_eq!(
        queue.cancel(&adopted.id, 2_200).unwrap_err().code(),
        "invalid_transition"
    );
}

#[test]
fn retryable_failure_requeues_and_increments_the_next_attempt() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let queue = FileQueue::new(root.path().join("store")).unwrap();
    let adopted = queue.adopt(request(&input, "retry")).unwrap();
    queue.claim_next("worker-a", 2_000, 500).unwrap().unwrap();

    let queued = queue
        .fail(&adopted.id, "worker-a", "temporary", true, 2_100)
        .unwrap();
    assert_eq!(queued.state, JobState::Queued);
    let retried = queue.claim_next("worker-b", 2_200, 500).unwrap().unwrap();
    assert_eq!(retried.attempt, 2);
    assert_eq!(retried.last_error.as_deref(), Some("temporary"));
}

#[test]
fn non_retryable_failure_is_terminal_and_durable() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let store = root.path().join("store");
    let queue = FileQueue::new(&store).unwrap();
    let adopted = queue.adopt(request(&input, "terminal-failure")).unwrap();
    queue.claim_next("worker-a", 2_000, 500).unwrap().unwrap();

    let failed = queue
        .fail(
            &adopted.id,
            "worker-a",
            "unsupported document",
            false,
            2_100,
        )
        .unwrap();

    assert_eq!(failed.state, JobState::Failed);
    assert_eq!(failed.last_error.as_deref(), Some("unsupported document"));
    assert!(queue.claim_next("worker-b", 2_200, 500).unwrap().is_none());
    drop(queue);
    let reopened = FileQueue::new(&store).unwrap();
    assert_eq!(
        reopened.get(&adopted.id).unwrap().unwrap().state,
        JobState::Failed
    );
}

#[test]
fn recovers_expired_leases_and_persists_cancellation() {
    let root = TempDir::new().unwrap();
    let first_input = source(&root, "first.pdf", b"first");
    let second_input = source(&root, "second.pdf", b"second");
    let store = root.path().join("store");
    let queue = FileQueue::new(&store).unwrap();
    let first = queue.adopt(request(&first_input, "recover")).unwrap();
    let second = queue.adopt(request(&second_input, "cancel")).unwrap();
    queue
        .claim_next("dead-worker", 2_000, 100)
        .unwrap()
        .unwrap();
    drop(queue);

    let reopened = FileQueue::new(&store).unwrap();
    assert_eq!(reopened.recover_expired(2_101).unwrap(), 1);
    let recovered = reopened
        .claim_next("new-worker", 2_200, 100)
        .unwrap()
        .unwrap();
    assert_eq!(recovered.id, first.id);
    assert_eq!(recovered.attempt, 2);
    assert_eq!(
        reopened.cancel(&second.id, 2_200).unwrap().state,
        JobState::Cancelled
    );
    drop(reopened);
    let reopened = FileQueue::new(&store).unwrap();
    assert_eq!(
        reopened.get(&second.id).unwrap().unwrap().state,
        JobState::Cancelled
    );
}

#[test]
fn removes_the_published_file_when_database_insert_fails() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let store = root.path().join("store");
    let queue = FileQueue::new(&store).unwrap();
    let database = Connection::open(store.join("processing.sqlite")).unwrap();
    database
        .execute_batch(
            "create trigger reject_jobs before insert on processing_jobs
             begin select raise(abort, 'forced failure'); end;",
        )
        .unwrap();
    drop(database);

    assert_eq!(
        queue
            .adopt(request(&input, "db-failure"))
            .unwrap_err()
            .code(),
        "storage_unavailable"
    );
    assert_eq!(queue.job_count().unwrap(), 0);
    assert_eq!(
        fs::read_dir(store.join("resources/incoming/incoming"))
            .map(|entries| entries.count())
            .unwrap_or(0),
        0
    );
}

#[test]
fn rejects_resource_and_file_name_traversal() {
    let root = TempDir::new().unwrap();
    let input = source(&root, "source.pdf", b"receipt");
    let queue = FileQueue::new(root.path().join("store")).unwrap();
    let mut traversal = request(&input, "traversal");
    traversal.resource_id = "../outside";
    assert_eq!(queue.adopt(traversal).unwrap_err().code(), "invalid_input");

    let mut traversal = request(&input, "traversal-name");
    traversal.original_name = "../secret.pdf";
    assert_eq!(queue.adopt(traversal).unwrap_err().code(), "invalid_input");
}
