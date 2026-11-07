use std::env;
use std::error::Error;

use datapath_form_api::{
    build_router_with_contract_pipeline, load_contract_assertion_registry,
    load_contract_mapping_registry, load_extraction_registry, load_registry,
    load_semantic_registry, load_stable_contract_registry, run_form_worker_once,
    ContractPipelineRegistries,
};
use datapath_form_core::FormRuntime;
use datapath_processing_core::{FileQueue, WorkerRun};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};
use tokio::net::TcpListener;

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let registry_path =
        env::var("DATA_TYPE_REGISTRY_PATH").unwrap_or_else(|_| "/runtime/data-types.json".into());
    let storage_root = env::var("STORAGE_ROOT").unwrap_or_else(|_| "/data".into());
    let extraction_registry_path = env::var("EXTRACTION_FORMAT_REGISTRY_PATH")
        .unwrap_or_else(|_| "/runtime/extraction-formats.json".into());
    let semantic_registry_path = env::var("SOURCE_FORMAT_REGISTRY_PATH")
        .unwrap_or_else(|_| "/runtime/source-formats.json".into());
    let mapping_registry_path = env::var("CONTRACT_MAPPING_REGISTRY_PATH")
        .unwrap_or_else(|_| "/runtime/contract-mappings.json".into());
    let contract_registry_path = env::var("STABLE_CONTRACT_REGISTRY_PATH")
        .unwrap_or_else(|_| "/runtime/stable-contracts.json".into());
    let assertion_registry_path = env::var("CONTRACT_ASSERTION_REGISTRY_PATH")
        .unwrap_or_else(|_| "/runtime/contract-assertions.json".into());
    let port = env::var("PORT")
        .unwrap_or_else(|_| "3000".into())
        .parse::<u16>()?;
    let registry = load_registry(registry_path)?;
    let formats = load_extraction_registry(extraction_registry_path)?;
    let semantics = load_semantic_registry(semantic_registry_path)?;
    let contracts = ContractPipelineRegistries::new(
        load_contract_mapping_registry(mapping_registry_path)?,
        load_stable_contract_registry(contract_registry_path)?,
        load_contract_assertion_registry(assertion_registry_path)?,
    )
    .with_storage(&storage_root, &registry)
    .map_err(std::io::Error::other)?;
    if env::args().nth(1).as_deref() == Some("--rebuild-transaction-history") {
        let args = env::args().skip(2).collect::<Vec<_>>();
        let (revision, import_ids) = args.split_first().ok_or_else(|| {
            std::io::Error::other("expected a mapping revision followed by raw import UUIDs")
        })?;
        let result = contracts
            .rebuild_transaction_history(revision, import_ids)
            .map_err(std::io::Error::other)?;
        println!("{result}");
        return Ok(());
    }
    if env::args().nth(1).as_deref() == Some("--worker-once") {
        let runtime = FormRuntime::from_registry(&storage_root, registry)?;
        contracts
            .migrate_banking_statement_timezones()
            .map_err(std::io::Error::other)?;
        let queue = FileQueue::new(Path::new(&storage_root).join("processing"))?;
        let worker = uuid::Uuid::new_v4().to_string();
        let now = SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as i64;
        let result = run_form_worker_once(
            &runtime,
            &queue,
            &formats,
            &semantics,
            Some(&contracts),
            &worker,
            now,
            300_000,
            20 * 1024 * 1024,
        )
        .map_err(std::io::Error::other)?;
        println!("{result:?}");
        if matches!(result, WorkerRun::Failed(_)) {
            return Err(std::io::Error::other("File processing failed").into());
        }
        return Ok(());
    }
    let application =
        build_router_with_contract_pipeline(registry, storage_root, formats, semantics, contracts)?;
    let listener = TcpListener::bind(("0.0.0.0", port)).await?;
    println!("Datapath Rust form API listening on port {port}");
    axum::serve(listener, application).await?;
    Ok(())
}
