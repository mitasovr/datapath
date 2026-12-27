//! Private setup API. Only the gateway publishes a port.
use axum::routing::get;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let app = datapath_rest::setup::router("/registry".into(), "/grants".into())
        .route("/healthz", get(|| async { "ok" }));
    let listener = tokio::net::TcpListener::bind("0.0.0.0:3000").await?;
    axum::serve(listener, app).await?;
    Ok(())
}
