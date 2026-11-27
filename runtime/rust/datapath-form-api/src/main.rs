use std::env;
use std::error::Error;

use datapath_form_api::{build_router, load_registry};
use tokio::net::TcpListener;

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    if let Some(argument) = env::args().nth(1) {
        return Err(std::io::Error::other(format!("Unknown argument: {argument}")).into());
    }
    let registry_path =
        env::var("DATA_TYPE_REGISTRY_PATH").unwrap_or_else(|_| "/runtime/data-types.json".into());
    let storage_root = env::var("STORAGE_ROOT").unwrap_or_else(|_| "/data".into());
    let port = env::var("PORT")
        .unwrap_or_else(|_| "3000".into())
        .parse::<u16>()?;
    let registry = load_registry(registry_path)?;
    let application = build_router(registry, storage_root)?;
    let listener = TcpListener::bind(("0.0.0.0", port)).await?;
    println!("Datapath Rust form API listening on port {port}");
    axum::serve(listener, application).await?;
    Ok(())
}
