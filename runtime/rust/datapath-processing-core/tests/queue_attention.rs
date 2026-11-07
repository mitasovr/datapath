use datapath_processing_core::{AdoptRequest, DomainStage, FileQueue};
use tempfile::TempDir;

#[test]
fn discovers_only_attention_stages_without_exposing_file_content() {
    let root = TempDir::new().unwrap();
    let source = root.path().join("private-name.pdf");
    std::fs::write(&source, b"private document text").unwrap();
    let queue = FileQueue::new(root.path().join("queue")).unwrap();
    let job = queue
        .adopt(AdoptRequest {
            resource_id: "incoming_files",
            source_path: &source,
            original_name: "Roman Salary.pdf",
            media_type: "application/pdf",
            idempotency_key: "attention-1",
            now_ms: 1_000,
        })
        .unwrap();

    assert!(queue.attention_items().unwrap().is_empty());
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            1_100,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Extracting,
            DomainStage::Matching,
            1_200,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Matching,
            DomainStage::NeedsAgent,
            1_300,
        )
        .unwrap();
    queue
        .record_analysis(
            &job.id,
            &serde_json::json!({"resolution": "account holder Roman"}),
            1_350,
        )
        .unwrap();

    let items = queue.attention_items().unwrap();

    assert_eq!(items.len(), 1);
    assert_eq!(items[0].job_id, job.id);
    assert_eq!(items[0].stage, DomainStage::NeedsAgent);
    assert_eq!(items[0].resource_id, "incoming_files");
    assert_eq!(items[0].media_type, "application/pdf");
    assert_eq!(items[0].created_at, 1_000);
    assert_eq!(items[0].updated_at, 1_350);
    assert_eq!(items[0].diagnostic_code, None);
    assert_eq!(items[0].revision.len(), 64);
    let encoded = serde_json::to_string(&items[0]).unwrap();
    assert!(!encoded.contains("Roman"));
    assert!(!encoded.contains("private document"));
    assert_eq!(
        queue.get(&job.id).unwrap().unwrap().domain_stage,
        DomainStage::NeedsAgent
    );

    queue.cancel(&job.id, 1_400).unwrap();
    assert!(queue.attention_items().unwrap().is_empty());
}

#[test]
fn revision_changes_only_when_attention_metadata_changes() {
    let root = TempDir::new().unwrap();
    let source = root.path().join("input.csv");
    std::fs::write(&source, b"a,b\n1,2").unwrap();
    let queue = FileQueue::new(root.path().join("queue")).unwrap();
    let job = queue
        .adopt(AdoptRequest {
            resource_id: "incoming_files",
            source_path: &source,
            original_name: "input.csv",
            media_type: "text/csv",
            idempotency_key: "attention-2",
            now_ms: 2_000,
        })
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            2_100,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Extracting,
            DomainStage::Matching,
            2_200,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Matching,
            DomainStage::NeedsAgent,
            2_300,
        )
        .unwrap();

    let first = queue.attention_items().unwrap();
    let repeated = queue.attention_items().unwrap();
    assert_eq!(first, repeated);

    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::NeedsAgent,
            DomainStage::Matching,
            2_400,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Matching,
            DomainStage::NeedsInput,
            2_500,
        )
        .unwrap();
    let changed = queue.attention_items().unwrap();
    assert_ne!(changed[0].revision, first[0].revision);
    assert_eq!(changed[0].stage, DomainStage::NeedsInput);
}

#[test]
fn resumes_attention_with_revision_guard_and_keeps_immutable_extraction() {
    let root = TempDir::new().unwrap();
    let source = root.path().join("input.csv");
    std::fs::write(&source, b"a,b\n1,2").unwrap();
    let queue = FileQueue::new(root.path().join("queue")).unwrap();
    let job = queue
        .adopt(AdoptRequest {
            resource_id: "incoming_files",
            source_path: &source,
            original_name: "input.csv",
            media_type: "text/csv",
            idempotency_key: "attention-resume",
            now_ms: 3_000,
        })
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            3_100,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Extracting,
            DomainStage::Matching,
            3_200,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "extracted_dataset",
            "v1",
            &serde_json::json!({"immutable": true}),
            3_210,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "semantic_resolution",
            "v1",
            &serde_json::json!({"status": "no_match"}),
            3_220,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "mapping_resolution",
            "v1",
            &serde_json::json!({"status": "needs_confirmation"}),
            3_230,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Matching,
            DomainStage::NeedsInput,
            3_300,
        )
        .unwrap();
    let revision = queue.attention_items().unwrap()[0].revision.clone();

    let stale = queue
        .resume_attention(&job.id, "stale-revision", 3_400)
        .unwrap_err();
    assert_eq!(stale.code(), "revision_conflict");
    assert_eq!(
        queue.get(&job.id).unwrap().unwrap().domain_stage,
        DomainStage::NeedsInput
    );

    let resumed = queue.resume_attention(&job.id, &revision, 3_500).unwrap();
    assert_eq!(resumed.domain_stage, DomainStage::Matching);
    assert!(queue
        .get_artifact(&job.id, "extracted_dataset", "v1")
        .unwrap()
        .is_some());
    assert_eq!(
        queue
            .get_artifact(&job.id, "semantic_resolution", "v1")
            .unwrap(),
        None
    );
    assert_eq!(
        queue
            .get_artifact(&job.id, "mapping_resolution", "v1")
            .unwrap(),
        None
    );
}
