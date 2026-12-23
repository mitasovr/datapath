//! Execute one read-only NDC collection query using a trusted REST_MANIFEST.
//! The caller owns resource selection. Requests never supply SQL, files or URLs.
use anyhow::{ensure, Context, Result};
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
    predicate: Option<Value>,
    aggregates: Option<Value>,
    order_by: Option<Value>,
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
use tokio::{process::Command, sync::Semaphore};

struct Resource {
    schema: Value,
    source: Source,
}
enum Source {
    Rest(PathBuf),
    File(PathBuf),
}

impl Resource {
    fn open(id: &str) -> Result<Self> {
        ensure!(identifier(id), "invalid resource");
        let dir =
            PathBuf::from(env::var_os("DUCKDB_REGISTRY").unwrap_or_else(|| "/registry".into()));
        let mut config: Value = serde_json::from_slice(&fs::read(dir.join(format!("{id}.json")))?)?;
        let storage = &config["storage"];
        ensure!(storage["driver"] == "duckdb", "unknown driver");
        let source = if storage["manifest"] == "rest.yaml" {
            Source::Rest(dir.join(format!("{id}.yaml")))
        } else {
            ensure!(storage["path"].is_string(), "missing database");
            let files =
                PathBuf::from(env::var_os("DUCKDB_FILES").unwrap_or_else(|| "/databases".into()));
            Source::File(files.join(format!("{id}.duckdb")))
        };
        Ok(Self {
            schema: config["schema"].take(),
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

async fn read(request: Request, resource: &Resource) -> Result<Value> {
    let q = request.query;
    ensure!(
        request.arguments.is_empty()
            && request.collection_relationships.is_empty()
            && request.variables.is_none()
            && q.predicate.is_none()
            && q.aggregates.is_none()
            && q.order_by.is_none()
            && q.groups.is_none(),
        "unsupported NDC query"
    );
    let table = request.collection;
    ensure!(identifier(&table), "invalid table");
    let columns = resource.columns(&table)?;
    let mut projection = Vec::new();
    for field in q.fields.values() {
        ensure!(
            field.r#type == "column"
                && field.fields.is_none()
                && field.arguments.is_empty()
                && identifier(&field.column)
                && columns.contains_key(&field.column),
            "unsupported column"
        );
        projection.push(format!("\"{}\"", field.column));
    }
    projection.sort();
    projection.dedup();
    if projection.is_empty() {
        projection.push("1".to_string());
    }
    if q.limit == Some(0) {
        return Ok(json!([{"rows":[]}]));
    }
    let mut command = Command::new(env::var_os("DUCKDB").unwrap_or_else(|| "duckdb".into()));
    command.kill_on_drop(true).args([
        "-init",
        "/dev/null",
        "-no-agent",
        "-batch",
        "-bail",
        "-json",
    ]);
    let fields = projection.join(",");
    let mut sql = match &resource.source {
        Source::Rest(path) => {
            let extension = env::current_exe()?
                .ancestors()
                .nth(2)
                .context("missing extension directory")?
                .join("rest.duckdb_extension");
            command.arg("-unsigned").env("REST_MANIFEST", path);
            format!(
                "LOAD '{}'; SELECT {fields} FROM rest_scan('{table}')",
                extension.display().to_string().replace('\'', "''")
            )
        }
        Source::File(path) => {
            command.arg("-readonly").arg(path);
            format!("SET enable_external_access=false; SELECT {fields} FROM \"{table}\"")
        }
    };
    if let Some(limit) = q.limit {
        sql.push_str(&format!(" LIMIT {limit}"))
    }
    if let Some(offset) = q.offset {
        sql.push_str(&format!(" OFFSET {offset}"))
    }
    // Bound the bytes before deserialization. Dropping the child on timeout
    // or overflow stops the scan without returning a partial result.
    let bytes = tokio::time::timeout(Duration::from_secs(30), async {
        use std::process::Stdio;
        use tokio::io::AsyncReadExt;
        const MAX_OUTPUT: u64 = 16 * 1024 * 1024;
        let mut child = command.args(["-c", &sql]).stdout(Stdio::piped()).spawn()?;
        let mut bytes = Vec::new();
        child
            .stdout
            .take()
            .context("missing DuckDB stdout")?
            .take(MAX_OUTPUT + 1)
            .read_to_end(&mut bytes)
            .await?;
        ensure!(
            bytes.len() as u64 <= MAX_OUTPUT,
            "DuckDB result exceeds 16 MiB"
        );
        ensure!(child.wait().await?.success(), "DuckDB query failed");
        Ok::<_, anyhow::Error>(bytes)
    })
    .await??;
    let records: Vec<Map<String, Value>> = serde_json::from_slice(&bytes)?;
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
    let _slot = slots
        .try_acquire()
        .map_err(|_| failure(StatusCode::SERVICE_UNAVAILABLE, "DuckDB busy"))?;
    let resource = resource(&id)?;
    read(request, &resource).await.map(Json).map_err(|err| {
        eprintln!("DuckDB {id}: {err}");
        failure(StatusCode::BAD_REQUEST, "DuckDB query failed")
    })
}

#[tokio::main]
async fn main() -> Result<()> {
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
            .with_state(Arc::new(Semaphore::new(4)));
        let listener = tokio::net::TcpListener::bind(
            env::var("BIND").unwrap_or_else(|_| "0.0.0.0:3000".into()),
        )
        .await?;
        println!("{}", listener.local_addr()?);
        axum::serve(listener, app).await?;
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
            &Resource {
                schema,
                source: Source::Rest(path)
            }
        )
        .await?
    );
    Ok(())
}
