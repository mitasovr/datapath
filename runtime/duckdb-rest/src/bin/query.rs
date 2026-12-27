//! Serve NDC reads and private journal operations for registered DuckDB resources.
//! The caller owns resource selection. Requests never supply SQL, files or URLs.
use anyhow::{ensure, Context, Result};
#[path = "../cache.rs"]
mod cache;
#[path = "../engine.rs"]
mod engine;
#[path = "../filters.rs"]
mod filters;
#[path = "../infer.rs"]
mod infer;
#[path = "../journal.rs"]
mod journal;
#[path = "../owner.rs"]
mod owner;
use datapath_rest::rest_config;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::{
    collections::BTreeMap,
    env, fs,
    io::{self, Read},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    collection: String,
    #[serde(default)]
    arguments: Map<String, Value>,
    #[serde(default)]
    collection_relationships: Map<String, Value>,
    variables: Option<Value>,
    query: Query,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Query {
    fields: BTreeMap<String, Field>,
    limit: Option<u32>,
    offset: Option<u32>,
    predicate: Option<filters::Predicate>,
    aggregates: Option<Value>,
    order_by: Option<filters::OrderBy>,
    groups: Option<Value>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Field {
    r#type: String,
    column: String,
    fields: Option<Value>,
    #[serde(default)]
    arguments: Map<String, Value>,
}

use axum::{
    extract::{DefaultBodyLimit, Path, State},
    http::StatusCode,
    routing::{get, post},
    Json, Router,
};
use std::{path::PathBuf, sync::Arc, time::Duration};
use tokio::sync::Semaphore;

struct Resource {
    journals: Value,
    secret: Option<PathBuf>,
    schema: Value,
    source: Source,
}
enum Source {
    Rest(PathBuf),
    File(PathBuf),
    Database {
        path: PathBuf,
        manifest: Option<PathBuf>,
    },
}

impl Resource {
    fn open(id: &str) -> Result<Self> {
        ensure!(identifier(id), "invalid resource");
        let dir =
            PathBuf::from(env::var_os("DUCKDB_REGISTRY").unwrap_or_else(|| "/registry".into()));
        let mut config: Value = serde_json::from_slice(&fs::read(dir.join(format!("{id}.json")))?)?;
        let storage = &config["storage"];
        ensure!(storage["driver"] == "duckdb", "unknown driver");
        let manifest = config.get("rest").map(|_| dir.join(format!("{id}.json")));
        let source = if storage["manifest"] == "rest.yaml" {
            Source::Rest(dir.join(format!("{id}.yaml")))
        } else if config["managed"] == true {
            let name = storage["path"].as_str().context("missing database")?;
            ensure!(
                name.strip_suffix(".duckdb").is_some_and(|stem| {
                    !stem.is_empty()
                        && stem
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
                }),
                "invalid DuckDB path"
            );
            let root =
                PathBuf::from(env::var_os("DUCKDB_FILES").unwrap_or_else(|| "/databases".into()));
            Source::Database {
                path: root.join(id).join(name),
                manifest,
            }
        } else {
            ensure!(storage["path"].is_string(), "missing database");
            let files =
                PathBuf::from(env::var_os("DUCKDB_FILES").unwrap_or_else(|| "/databases".into()));
            Source::File(files.join(format!("{id}.duckdb")))
        };
        Ok(Self {
            secret: Some(
                PathBuf::from(env::var_os("REST_GRANTS_DIR").unwrap_or_else(|| "/grants".into()))
                    .join(id),
            ),
            schema: config["schema"].take(),
            journals: config["journals"].take(),
            source,
        })
    }

    fn columns(&self, table: &str) -> Result<&Map<String, Value>> {
        let schema = &self.schema["schema"];
        let collection = schema["collections"]
            .as_array()
            .context("missing collections")?
            .iter()
            .find(|c| c["name"] == table)
            .context("unknown table")?;
        let name = collection["type"]
            .as_str()
            .context("missing collection type")?;
        schema["object_types"][name]["fields"]
            .as_object()
            .context("missing columns")
    }
}

fn identifier(value: &str) -> bool {
    !value.is_empty()
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

fn execute(request: Request, resource: &Resource, cancel: &engine::Cancel) -> Result<Value> {
    let q = request.query;
    ensure!(
        request.arguments.is_empty()
            && request.collection_relationships.is_empty()
            && request.variables.is_none()
            && q.aggregates.is_none()
            && q.groups.is_none(),
        "unsupported NDC query"
    );
    let table = request.collection;
    ensure!(identifier(&table), "invalid table");
    let mut columns = filters::Columns::new(resource.columns(&table)?);
    let mut projection = Vec::new();
    for field in q.fields.values() {
        ensure!(
            field.r#type == "column" && field.fields.is_none() && field.arguments.is_empty(),
            "unsupported column"
        );
        projection.push(columns.select(&field.column)?);
    }
    projection.sort();
    projection.dedup();
    if projection.is_empty() {
        projection.push("1".to_string());
    }
    let fields = projection.join(",");
    let from = match &resource.source {
        Source::Rest(_) => format!("rest_scan('{table}')"),
        Source::Database { .. } => format!("main.\"{table}\""),
        Source::File(_) => format!("\"{table}\""),
    };
    let mut sql = format!("SELECT {fields} FROM {from}");
    let mut params = Vec::new();
    if let Some(predicate) = &q.predicate {
        sql.push_str(" WHERE ");
        sql.push_str(&predicate.sql(&mut columns, &mut params)?);
    }
    if let Some(order) = &q.order_by {
        order.apply(&mut columns, &mut sql)?;
    }
    if q.limit == Some(0) {
        return Ok(json!([{"rows":[]}]));
    }
    if let Some(limit) = q.limit {
        sql.push_str(&format!(" LIMIT {limit}"))
    }
    if let Some(offset) = q.offset {
        sql.push_str(&format!(" OFFSET {offset}"))
    }
    let cache_key = serde_json::to_string(&(&sql, &params))?;
    let (lease, pending) = owner::Lease::acquire(resource, Some(&cache_key))?;
    if let Some(bytes) = pending.as_ref().and_then(cache::Ticket::get) {
        return project(&bytes, &q);
    }
    let session = lease.engine().connect()?;
    if matches!(resource.source, Source::Database { .. }) {
        session.exec(&columns.hint(&table))?;
    }
    let bytes = session.read_bound(&sql, &params, cancel)?;
    let result = project(&bytes, &q)?;
    cancel.check()?;
    if let Some(key) = pending {
        key.insert(bytes);
    }
    Ok(result)
}

async fn read(
    request: Request,
    resource: Resource,
    slot: Option<tokio::sync::OwnedSemaphorePermit>,
) -> Result<Value> {
    let cancel = engine::Cancel::default();
    let _guard = engine::InterruptOnDrop(cancel.clone());
    let worker = cancel;
    let work = tokio::task::spawn_blocking(move || {
        let _slot = slot;
        execute(request, &resource, &worker)
    });
    tokio::time::timeout(Duration::from_secs(30), work).await??
}

fn project(bytes: &[u8], q: &Query) -> Result<Value> {
    let records: Vec<Map<String, Value>> = serde_json::from_slice(bytes)?;
    let mut rows = Vec::with_capacity(records.len());
    for record in records {
        let mut row = Map::new();
        for (alias, field) in &q.fields {
            row.insert(
                alias.clone(),
                record.get(&field.column).context("missing column")?.clone(),
            );
        }
        rows.push(row);
    }
    Ok(json!([{"rows":rows}]))
}

type Failure = (StatusCode, Json<Value>);

fn failure(code: StatusCode, message: &str) -> Failure {
    (code, Json(json!({"message":message,"details":{}})))
}

fn resource(id: &str) -> std::result::Result<Resource, Failure> {
    Resource::open(id).map_err(|_| failure(StatusCode::NOT_FOUND, "Unknown DuckDB resource"))
}

async fn query(
    Path(id): Path<String>,
    State(slots): State<Arc<Semaphore>>,
    Json(request): Json<Request>,
) -> std::result::Result<Json<Value>, Failure> {
    let slot = slots
        .try_acquire_owned()
        .map_err(|_| failure(StatusCode::SERVICE_UNAVAILABLE, "DuckDB busy"))?;
    let resource = resource(&id)?;
    read(request, resource, Some(slot))
        .await
        .map(Json)
        .map_err(|err| {
            eprintln!("DuckDB {id}: {err}");
            failure(StatusCode::BAD_REQUEST, "DuckDB query failed")
        })
}

#[tokio::main]
async fn main() -> Result<()> {
    if env::args().nth(1).as_deref() == Some("infer") {
        return infer::from_stdin(env::args().nth(2).unwrap_or_default());
    }
    if env::args().nth(1).as_deref() == Some("serve") {
        let app = Router::new()
            .route("/healthz", get(|| async { "ok" }))
            .route("/ndc/{id}/query", post(query))
            .route(
                "/ndc/{id}/schema",
                get(|Path(id): Path<String>| async move {
                    resource(&id).map(|r| Json(r.schema["schema"].clone()))
                }),
            )
            .route(
                "/ndc/{id}/capabilities",
                get(|Path(id): Path<String>| async move {
                    resource(&id).map(|r| Json(r.schema["capabilities"].clone()))
                }),
            )
            .layer(DefaultBodyLimit::max(65536))
            .with_state(Arc::new(Semaphore::new(4)))
            .merge(journal::router()?);
        let listener = tokio::net::TcpListener::bind(
            env::var("BIND").unwrap_or_else(|_| "0.0.0.0:3000".into()),
        )
        .await?;
        println!("{}", listener.local_addr()?);
        use tokio::signal::unix::{signal, SignalKind};
        let mut stop = signal(SignalKind::terminate())?;
        axum::serve(listener, app)
            .with_graceful_shutdown(async move {
                tokio::select! {
                    _ = stop.recv() => (),
                    _ = tokio::signal::ctrl_c() => (),
                }
            })
            .await?;
        return Ok(());
    }
    let mut bytes = Vec::new();
    io::stdin().take(65537).read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= 65536, "query too large");
    let request: Request = serde_json::from_slice(&bytes)?;
    let path = PathBuf::from(env::var("REST_MANIFEST")?);
    let config: Value = serde_yaml_ng::from_slice(&fs::read(&path)?)?;
    let table = &request.collection;
    let schema = json!({"schema":{"collections":[{"name":table,"type":"row"}],
        "object_types":{"row":{"fields":config["tables"][table]["columns"]}}}});
    println!(
        "{}",
        read(
            request,
            Resource {
                schema,
                secret: None,
                journals: Value::Null,
                source: Source::Rest(path)
            },
            None
        )
        .await?
    );
    Ok(())
}
