use datapath_data_contracts::{
    ExtractedDataset, SemanticCandidate, SemanticRegistry, SemanticResolution, SemanticStatus,
    SqlAssertionSet, SqlAssertionStatus, StableContractRegistry, StableContractStatus,
    TRANSACTION_V1_SCHEMA,
};
use datapath_processing_core::{
    run_domain_pipeline, run_stored_file_pipeline, DomainPipelineSteps, DomainStage,
    FileDescriptor, FilePipelineSteps, FileQueue, PipelineExtraction, PipelinePublication,
};
use serde_json::{json, Value};
use std::cell::Cell;
use std::collections::BTreeMap;
use tempfile::TempDir;

struct Steps {
    extract_calls: Cell<u32>,
    match_calls: Cell<u32>,
    matched: bool,
    reject: bool,
    needs_input: bool,
}

impl DomainPipelineSteps for Steps {
    fn extract(&self, _job: &datapath_processing_core::Job) -> Result<PipelineExtraction, String> {
        self.extract_calls.set(self.extract_calls.get() + 1);
        Ok(PipelineExtraction::Dataset { dataset: dataset() })
    }
    fn match_source(&self, _dataset: &ExtractedDataset) -> Result<SemanticResolution, String> {
        self.match_calls.set(self.match_calls.get() + 1);
        let candidate = SemanticCandidate {
            id: "bank-a".into(),
            version: "1".into(),
            table_roles: BTreeMap::new(),
        };
        Ok(if self.matched {
            SemanticResolution {
                status: SemanticStatus::Matched,
                selected: Some(candidate.clone()),
                candidates: vec![candidate],
                diagnostics: vec![],
            }
        } else {
            SemanticResolution {
                status: SemanticStatus::NoMatch,
                selected: None,
                candidates: vec![],
                diagnostics: vec![],
            }
        })
    }
    fn map_validate_publish(
        &self,
        _dataset: &ExtractedDataset,
        _selected: &SemanticCandidate,
    ) -> Result<PipelinePublication, String> {
        if self.reject {
            Err("contract rejected".into())
        } else if self.needs_input {
            Ok(PipelinePublication::NeedsInput(json!({
                "code": "MAPPING_NEEDS_CONFIRMATION"
            })))
        } else {
            Ok(PipelinePublication::Published(json!({"published": 1})))
        }
    }
}

fn dataset() -> ExtractedDataset {
    serde_json::from_value(json!({
        "version": "extracted-dataset/v1",
        "source": {"sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "original_name": "statement.xls", "media_type": "application/vnd.ms-excel", "byte_size": 5},
        "extractor": {"id": "test", "version": "1", "providers": []},
        "status": "accepted", "tables": [], "quality": {"score": 1.0}, "diagnostics": []
    })).unwrap()
}
fn job(queue: &FileQueue) -> datapath_processing_core::Job {
    queue
        .adopt_bytes_in_context(
            "incoming",
            "bank-a/roman",
            "upload-1",
            "statement.xls",
            "application/vnd.ms-excel",
            b"bytes",
            1_000,
        )
        .unwrap()
}
fn steps(matched: bool, reject: bool) -> Steps {
    Steps {
        extract_calls: Cell::new(0),
        match_calls: Cell::new(0),
        matched,
        reject,
        needs_input: false,
    }
}

#[test]
fn mapping_confirmation_stops_at_needs_input_without_publication() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = job(&queue);
    let mut steps = steps(true, false);
    steps.needs_input = true;

    let result = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap();

    assert_eq!(result.domain_stage, DomainStage::NeedsInput);
    assert_eq!(
        queue
            .get_artifact(&job.id, "mapping_resolution", "v1")
            .unwrap(),
        Some(json!({"code": "MAPPING_NEEDS_CONFIRMATION"}))
    );
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap(),
        None
    );
}

#[test]
fn known_file_runs_to_a_durable_publication_result() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = job(&queue);
    let steps = steps(true, false);
    let result = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap();
    assert_eq!(result.domain_stage, DomainStage::Completed);
    assert_eq!(steps.extract_calls.get(), 1);
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap(),
        Some(json!({"published": 1}))
    );
}

#[test]
fn unknown_file_stops_at_needs_agent_with_durable_evidence() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = job(&queue);
    let result = run_domain_pipeline(&queue, &job.id, &steps(false, false), 2_000).unwrap();
    assert_eq!(result.domain_stage, DomainStage::NeedsAgent);
    assert!(queue
        .get_artifact(&job.id, "extracted_dataset", "v1")
        .unwrap()
        .is_some());
    assert!(queue
        .get_artifact(&job.id, "semantic_resolution", "v1")
        .unwrap()
        .is_some());
}

#[test]
fn resumes_from_extraction_checkpoint_and_failure_blocks_publication() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = job(&queue);
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            1_100,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "extracted_dataset",
            "v1",
            &serde_json::to_value(dataset()).unwrap(),
            1_200,
        )
        .unwrap();
    let steps = steps(true, true);
    let error = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap_err();
    assert_eq!(error.code(), "pipeline_failed");
    assert_eq!(steps.extract_calls.get(), 0);
    assert_eq!(
        queue.get(&job.id).unwrap().unwrap().domain_stage,
        DomainStage::Failed
    );
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap(),
        None
    );
}

#[test]
fn reuses_a_cached_semantic_resolution() {
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = job(&queue);
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Pending,
            DomainStage::Extracting,
            1_100,
        )
        .unwrap();
    queue
        .put_artifact(
            &job.id,
            "extracted_dataset",
            "v1",
            &serde_json::to_value(dataset()).unwrap(),
            1_200,
        )
        .unwrap();
    queue
        .transition_domain_stage(
            &job.id,
            DomainStage::Extracting,
            DomainStage::Matching,
            1_300,
        )
        .unwrap();
    let candidate = SemanticCandidate {
        id: "bank-a".into(),
        version: "1".into(),
        table_roles: BTreeMap::new(),
    };
    let cached = SemanticResolution {
        status: SemanticStatus::Matched,
        selected: Some(candidate.clone()),
        candidates: vec![candidate],
        diagnostics: vec![],
    };
    queue
        .put_artifact(
            &job.id,
            "semantic_resolution",
            "v1",
            &serde_json::to_value(cached).unwrap(),
            1_400,
        )
        .unwrap();
    let steps = steps(true, false);

    let result = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap();

    assert_eq!(result.domain_stage, DomainStage::Completed);
    assert_eq!(steps.extract_calls.get(), 0);
    assert_eq!(steps.match_calls.get(), 0);
}

#[test]
fn real_biff_xls_runs_through_extraction_and_semantic_matching() {
    const XLS: &[u8] = include_bytes!("fixtures/biff-statement-source.xls");
    let registry = SemanticRegistry::from_value(json!({
        "version": 1,
        "formats": [{
            "id": "bank-biff", "version": "1",
            "tables": [{
                "role": "transaction_history", "min": 1, "max": 1,
                "schema": {
                    "type": "object",
                    "required": ["name", "columns", "rows"],
                    "properties": {
                        "name": {"const": "biff-statement-source"},
                        "columns": {"const": ["Date", "Description", "Amount", "Posted"]},
                        "rows": {"type": "array", "minItems": 1}
                    }
                }
            }]
        }]
    }))
    .unwrap();
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming",
            "bank-a/roman",
            "upload-real",
            "statement.xls",
            "application/vnd.ms-excel",
            XLS,
            1_000,
        )
        .unwrap();
    let contracts = StableContractRegistry::from_value(json!({
        "version": 1,
        "contracts": [{"id": "transactions", "version": "v1", "schema": serde_json::from_str::<Value>(TRANSACTION_V1_SCHEMA).unwrap()}]
    })).unwrap();
    let assertions = SqlAssertionSet::from_value(json!({
        "version": 1, "dialect": "sqlite", "view": "published_transactions",
        "assertions": [
            {"id": "key_present", "type": "non_null", "column": "unique_key"},
            {"id": "key_unique", "type": "unique", "columns": ["unique_key"], "scope": ["provider_id", "subject_id"]}
        ]
    })).unwrap();
    let publication_db = rusqlite::Connection::open_in_memory().unwrap();
    publication_db.execute_batch(
        "CREATE TABLE published_transactions (provider_id TEXT, subject_id TEXT, unique_key TEXT);"
    ).unwrap();
    let steps = FilePipelineSteps::new(
        XLS,
        FileDescriptor {
            name: "statement.xls",
            media_type: "application/vnd.ms-excel",
        },
        20 * 1024 * 1024,
        &registry,
        |dataset: &ExtractedDataset, selected: &SemanticCandidate| {
            assert_eq!(selected.id, "bank-biff");
            assert_eq!(dataset.tables[0].rows[0].cells[1].value, "Coffee");
            assert!(!dataset.tables[0].rows[0].cells[0].evidence.is_empty());
            let rows = dataset.tables[0].rows.iter().enumerate().map(|(index, row)| json!({
                "contract": "transactions/v1",
                "id": if index == 0 {"11111111-1111-4111-8111-111111111111"} else {"22222222-2222-4222-8222-222222222222"},
                "provenance": {"source_file_sha256": dataset.source.sha256, "source_format_id": selected.id, "source_format_version": selected.version, "source_table_id": dataset.tables[0].id, "source_row_index": index},
                "subject_id": "roman", "provider_id": "bank-a",
                "occurred_at": if index == 0 {"2026-10-20T00:00:00Z"} else {"2026-10-21T00:00:00Z"},
                "value": row.cells[2].value, "currency": "EUR", "unique_key": format!("bank-a-{index}")
            })).collect::<Vec<_>>();
            let validation =
                contracts.validate_rows("transactions", "v1", "published_transactions", &rows);
            assert_eq!(validation.status, StableContractStatus::Accepted);
            for (index, _) in rows.iter().enumerate() {
                publication_db
                    .execute(
                        "INSERT INTO published_transactions VALUES ('bank-a', 'roman', ?1)",
                        [format!("bank-a-{index}")],
                    )
                    .unwrap();
            }
            assert_eq!(
                assertions.evaluate_sqlite(&publication_db).unwrap().status,
                SqlAssertionStatus::Accepted
            );
            Ok(json!({"published": rows.len()}))
        },
    );

    let result = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap();

    assert_eq!(result.domain_stage, DomainStage::Completed);
    assert_eq!(
        queue
            .get_artifact(&job.id, "publication_result", "v1")
            .unwrap(),
        Some(json!({"published": 2}))
    );
}

#[test]
fn unknown_pdf_checkpoints_layout_ir_and_needs_agent() {
    let pdf = native_text_pdf();
    let registry = SemanticRegistry::from_value(json!({"version": 1, "formats": []})).unwrap();
    let root = TempDir::new().unwrap();
    let queue = FileQueue::new(root.path()).unwrap();
    let job = queue
        .adopt_bytes_in_context(
            "incoming",
            "bank-a/roman",
            "pdf-1",
            "statement.pdf",
            "application/pdf",
            &pdf,
            1_000,
        )
        .unwrap();
    let steps = FilePipelineSteps::new(
        &pdf,
        FileDescriptor {
            name: "statement.pdf",
            media_type: "application/pdf",
        },
        1024 * 1024,
        &registry,
        |_dataset: &ExtractedDataset, _selected: &SemanticCandidate| -> Result<Value, String> {
            panic!("unknown PDF must not publish")
        },
    );

    let result = run_domain_pipeline(&queue, &job.id, &steps, 2_000).unwrap();

    assert_eq!(result.domain_stage, DomainStage::NeedsAgent);
    let layout = queue
        .get_artifact(&job.id, "layout_ir", "v1")
        .unwrap()
        .unwrap();
    assert_eq!(layout["observations"][0]["text"], "Id");
    let dataset = queue
        .get_artifact(&job.id, "extracted_dataset", "v1")
        .unwrap()
        .unwrap();
    assert_eq!(dataset["status"], "ambiguous_format");
    assert_eq!(dataset["diagnostics"][0]["code"], "PDF_MAPPING_REQUIRED");
}

#[test]
fn worker_reopens_the_queue_and_resumes_the_stored_file_idempotently() {
    const XLS: &[u8] = include_bytes!("fixtures/biff-statement-source.xls");
    let registry = SemanticRegistry::from_value(json!({
        "version": 1,
        "formats": [{
            "id": "bank-biff", "version": "1",
            "tables": [{
                "role": "transaction_history", "min": 1, "max": 1,
                "schema": {
                    "type": "object",
                    "required": ["name", "columns", "rows"],
                    "properties": {
                        "name": {"const": "biff-statement-source"},
                        "columns": {"const": ["Date", "Description", "Amount", "Posted"]},
                        "rows": {"type": "array", "minItems": 1}
                    }
                }
            }]
        }]
    }))
    .unwrap();
    let root = TempDir::new().unwrap();
    let job_id = {
        let queue = FileQueue::new(root.path()).unwrap();
        queue
            .adopt_bytes_in_context(
                "incoming",
                "bank-a/roman",
                "worker-resume",
                "statement.xls",
                "application/vnd.ms-excel",
                XLS,
                1_000,
            )
            .unwrap()
            .id
    };
    let publish_calls = Cell::new(0);
    let queue = FileQueue::new(root.path()).unwrap();
    let publish = |_dataset: &ExtractedDataset, selected: &SemanticCandidate| {
        publish_calls.set(publish_calls.get() + 1);
        Ok(json!({"format": selected.id}))
    };

    let completed =
        run_stored_file_pipeline(&queue, &job_id, 20 * 1024 * 1024, &registry, publish, 2_000)
            .unwrap();
    let repeated =
        run_stored_file_pipeline(&queue, &job_id, 20 * 1024 * 1024, &registry, publish, 3_000)
            .unwrap();

    assert_eq!(completed.domain_stage, DomainStage::Completed);
    assert_eq!(repeated.domain_stage, DomainStage::Completed);
    assert_eq!(publish_calls.get(), 1);
}

fn native_text_pdf() -> Vec<u8> {
    let content = "BT /F1 12 Tf 1 0 0 1 50 750 Tm (Id) Tj ET";
    let objects = [
        "<< /Type /Catalog /Pages 2 0 R >>".to_owned(),
        "<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 600 800] >>".to_owned(),
        "<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
            .to_owned(),
        format!(
            "<< /Length {} >>\nstream\n{}\nendstream",
            content.len(),
            content
        ),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".to_owned(),
    ];
    let mut bytes = b"%PDF-1.4\n".to_vec();
    let mut offsets = vec![0];
    for (index, object) in objects.iter().enumerate() {
        offsets.push(bytes.len());
        bytes.extend_from_slice(format!("{} 0 obj\n{}\nendobj\n", index + 1, object).as_bytes());
    }
    let xref = bytes.len();
    bytes.extend_from_slice(format!("xref\n0 {}\n", offsets.len()).as_bytes());
    bytes.extend_from_slice(b"0000000000 65535 f \n");
    for offset in offsets.iter().skip(1) {
        bytes.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    bytes.extend_from_slice(
        format!(
            "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n",
            offsets.len()
        )
        .as_bytes(),
    );
    bytes
}
