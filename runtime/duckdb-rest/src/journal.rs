//! Private endpoint for validated Form API submissions. Routes choose only
//! registered resources and types. No caller-supplied paths or SQL.
use super::{engine, identifier, owner::Lease, Resource, Source};
use anyhow::{ensure, Context, Result};
use axum::{
    extract::{DefaultBodyLimit, Path, State},
    http::{header::AUTHORIZATION, StatusCode},
    middleware::{self, Next},
    response::Response,
    routing::post,
    Json, Router,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{collections::BTreeMap, env, fs, sync::Arc};
use subtle::ConstantTimeEq;

#[derive(Deserialize)]
pub struct Journal {
    table: String,
    columns: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, tag = "action", rename_all = "snake_case")]
enum Request {
    Describe {
        #[serde(rename = "type")]
        name: String,
    },
    Append {
        events: Vec<Value>,
        contracts: BTreeMap<String, String>,
    },
}

fn process(id: &str, request: Request) -> Result<Value> {
    let resource = Resource::open(id)?;
    ensure!(
        matches!(resource.source, Source::Database { .. }),
        "not a managed database"
    );
    let journals: BTreeMap<String, Journal> = serde_json::from_value(resource.journals.clone())?;
    let lookup = |name: &str| -> Result<&Journal> {
        let journal = journals.get(name).context("unknown journal")?;
        ensure!(
            identifier(&journal.table) && journal.columns.iter().all(|c| identifier(c)),
            "invalid journal"
        );
        Ok(journal)
    };
    let contract = |journal: &Journal| -> Result<String> {
        use sha2::{Digest, Sha256};
        let Source::Database { path, .. } = &resource.source else {
            anyhow::bail!("no managed path")
        };
        let file = path
            .file_name()
            .and_then(|n| n.to_str())
            .context("invalid filename")?;
        let bytes = serde_json::to_vec(&(file, &journal.table, &journal.columns))?;
        Ok(format!("{:x}", Sha256::digest(bytes)))
    };
    match request {
        Request::Describe { name } => {
            let journal = lookup(&name)?;
            let (lease, _) = Lease::acquire(&resource, None)?;
            let bytes = lease.engine().connect()?.read(
                &format!("DESCRIBE main.\"{}\"", journal.table),
                &Default::default(),
            )?;
            Ok(
                json!({"contract":contract(journal)?,"fields":serde_json::from_slice::<Value>(&bytes)?}),
            )
        }
        Request::Append { events, contracts } => {
            for (name, stamp) in &contracts {
                ensure!(
                    &contract(lookup(name)?)? == stamp,
                    "journal registry mismatch"
                );
            }
            ensure!(!events.is_empty(), "empty batch");
            let mut rows = Vec::with_capacity(events.len());
            for event in &events {
                let name = event["type"].as_str().context("missing type")?;
                ensure!(contracts.contains_key(name), "missing contract");
                let journal = lookup(name)?;
                ensure!(
                    event["uuid"].is_string() && event["created_at"].is_string(),
                    "missing system fields"
                );
                let mut columns = vec![String::from("uuid"), String::from("created_at")];
                columns.extend(journal.columns.iter().cloned());
                let values: Vec<_> = columns.iter().map(|name| event[name].clone()).collect();
                rows.push((&journal.table, columns, values));
            }
            let inserts: Vec<_> = rows
                .iter()
                .map(|(table, columns, values)| engine::Insert {
                    table,
                    columns,
                    values,
                })
                .collect();
            let (lease, _) = Lease::acquire(&resource, None)?;
            lease.append(&inserts)?;
            Ok(json!({"inserted":events.len()}))
        }
    }
}

async fn journal(
    Path(id): Path<String>,
    State(slots): State<Arc<tokio::sync::Semaphore>>,
    Json(req): Json<Request>,
) -> Result<Json<Value>, StatusCode> {
    let slot = slots
        .try_acquire_owned()
        .map_err(|_| StatusCode::SERVICE_UNAVAILABLE)?;
    tokio::task::spawn_blocking(move || {
        let _slot = slot;
        process(&id, req)
            .map(Json)
            .map_err(|_| StatusCode::BAD_REQUEST)
    })
    .await
    .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
}

async fn authorize(
    State(expected): State<Arc<String>>,
    req: axum::extract::Request,
    next: Next,
) -> Result<Response, StatusCode> {
    let actual = req
        .headers()
        .get(AUTHORIZATION)
        .ok_or(StatusCode::UNAUTHORIZED)?;
    if !bool::from(actual.as_bytes().ct_eq(expected.as_bytes())) {
        return Err(StatusCode::UNAUTHORIZED);
    }
    Ok(next.run(req).await)
}

pub fn router() -> Result<Router> {
    let Some(path) = env::var_os("DUCKDB_TOKEN_FILE") else {
        return Ok(Router::new());
    };
    let token = fs::read_to_string(path)?;
    ensure!(
        token.len() == 64 && token.bytes().all(|b| b.is_ascii_hexdigit()),
        "invalid service token"
    );
    let expected = Arc::new(format!("Bearer {token}"));
    Ok(Router::new()
        .route("/internal/{id}/journal", post(journal))
        // Authentication runs first. The Form API enforces the public JSON
        // and multipart limits before expanding files into typed events.
        .layer(DefaultBodyLimit::disable())
        .layer(middleware::from_fn_with_state(expected, authorize))
        .with_state(Arc::new(tokio::sync::Semaphore::new(4))))
}
