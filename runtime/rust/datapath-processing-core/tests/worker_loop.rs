use std::cell::Cell;

use datapath_processing_core::{run_worker_once, FileQueue, JobState, WorkerFailure, WorkerRun};
use tempfile::TempDir;

fn queued(queue: &FileQueue, name: &str, now_ms: i64) -> datapath_processing_core::Job {
    queue
        .adopt_bytes_in_context(
            "incoming",
            "bank-a/roman",
            name,
            &format!("{name}.xls"),
            "application/vnd.ms-excel",
            name.as_bytes(),
            now_ms,
        )
        .unwrap()
}

#[test]
fn retryable_worker_failure_requeues_then_completes_the_same_job() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = queued(&queue, "retry", 1_000);
    let calls = Cell::new(0);

    let first = run_worker_once(&queue, "worker-a", 2_000, 500, |_claimed| {
        calls.set(calls.get() + 1);
        Err(WorkerFailure::retryable("temporary dependency failure"))
    })
    .unwrap();
    assert_eq!(first, WorkerRun::Retried(job.id.clone()));
    assert_eq!(queue.get(&job.id).unwrap().unwrap().state, JobState::Queued);

    let second = run_worker_once(&queue, "worker-b", 2_100, 500, |_claimed| {
        calls.set(calls.get() + 1);
        Ok(())
    })
    .unwrap();
    assert_eq!(second, WorkerRun::Completed(job.id.clone()));
    let completed = queue.get(&job.id).unwrap().unwrap();
    assert_eq!(completed.state, JobState::Completed);
    assert_eq!(completed.attempt, 2);
    assert_eq!(calls.get(), 2);
}

#[test]
fn worker_recovers_expired_leases_and_ignores_cancelled_jobs() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let expired = queued(&queue, "expired", 1_000);
    queue.claim_next("dead-worker", 1_100, 50).unwrap().unwrap();
    let cancelled = queued(&queue, "cancelled", 1_200);
    queue.cancel(&cancelled.id, 1_250).unwrap();

    let run = run_worker_once(&queue, "new-worker", 1_151, 500, |_claimed| Ok(())).unwrap();
    assert_eq!(run, WorkerRun::Completed(expired.id.clone()));
    assert_eq!(queue.get(&expired.id).unwrap().unwrap().attempt, 2);
    assert_eq!(
        queue.get(&cancelled.id).unwrap().unwrap().state,
        JobState::Cancelled
    );
    assert_eq!(
        run_worker_once(&queue, "new-worker", 1_300, 500, |_claimed| Ok(())).unwrap(),
        WorkerRun::Idle
    );
}

#[test]
fn non_retryable_worker_failure_is_terminal() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = queued(&queue, "terminal", 1_000);

    let run = run_worker_once(&queue, "worker-a", 2_000, 500, |_claimed| {
        Err(WorkerFailure::terminal("invalid source declaration"))
    })
    .unwrap();

    assert_eq!(run, WorkerRun::Failed(job.id.clone()));
    assert_eq!(queue.get(&job.id).unwrap().unwrap().state, JobState::Failed);
    assert_eq!(
        run_worker_once(&queue, "worker-b", 2_100, 500, |_claimed| Ok(())).unwrap(),
        WorkerRun::Idle
    );
}
