mod ffi;
pub mod rest_config;
pub mod review;
pub mod setup;
use rest_config::RestConfig;
mod http;

use anyhow::{bail, ensure, Context, Result};
use indexmap::IndexMap;
use reqwest::Url;
use serde::Deserialize;
use serde_json::Value;
use std::collections::HashSet;

const MAX_PAGES: usize = 100;
const MAX_BYTES: u64 = 8 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    base_url: String,
    auth: Option<http::Auth>,
    cache_ttl_seconds: Option<u64>,
    #[serde(default)]
    retries: u8,
    requests_per_second: Option<u32>,
    tables: IndexMap<String, Table>,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Table {
    columns: IndexMap<String, Column>,
    list: List,
    get: Option<Get>,
}

#[derive(Clone, Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Column {
    Simple(Kind),
    Nested { r#type: Kind, path: String },
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "UPPERCASE")]
enum Kind {
    Bigint,
    Varchar,
    Double,
    Boolean,
}

impl Column {
    fn kind(&self) -> Kind {
        match self {
            Self::Simple(k) | Self::Nested { r#type: k, .. } => *k,
        }
    }

    fn read(&self, name: &str, row: &Value) -> Result<Option<String>> {
        let path = match self {
            Self::Simple(_) => name,
            Self::Nested { path, .. } => path,
        };
        let Some(value) = lookup(row, path).filter(|v| !v.is_null()) else {
            return Ok(None);
        };
        let text = match self.kind() {
            Kind::Bigint => value.as_i64().map(|n| n.to_string()),
            Kind::Varchar => value.as_str().map(String::from),
            Kind::Double => value.as_f64().map(|n| n.to_string()),
            Kind::Boolean => value.as_bool().map(|n| n.to_string()),
        };
        Ok(Some(text.with_context(|| {
            format!("incorrect type for column {name}")
        })?))
    }
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct List {
    path: String,
    #[serde(default)]
    records: String,
    #[serde(default)]
    filters: IndexMap<String, Filter>,
    pagination: Option<Pagination>,
}

#[derive(Clone, Copy, PartialEq, Eq, Hash, Deserialize)]
#[serde(rename_all = "lowercase")]
enum Op {
    Eq,
    Gt,
    Gte,
    Lt,
    Lte,
}

type Filter = IndexMap<Op, String>;

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Get {
    path: String,
    #[serde(default)]
    records: String,
    not_found: Option<u16>,
}

#[derive(Clone, Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Pagination {
    Cursor {
        parameter: String,
        next: String,
    },
    Number {
        #[serde(rename = "type")]
        kind: PageKind,
        parameter: String,
        #[serde(default)]
        start: u64,
        size_parameter: String,
        size: usize,
        #[serde(default)]
        stop: Stop,
    },
}

#[derive(Clone, Copy, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
enum Stop {
    #[default]
    Short,
    Empty,
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "lowercase")]
enum PageKind {
    Offset,
    Page,
}

fn lookup<'a>(value: &'a Value, path: &str) -> Option<&'a Value> {
    if path.is_empty() {
        return Some(value);
    }
    path.split('.').try_fold(value, |v, key| v.get(key))
}

struct Plan {
    base: String,
    offline: bool,
    policy: http::Policy,
    table: Table,
}

// Every bind and scan within the same SQL statement must see the
// configuration pinned by the NDC parent, even during credential rotation.
fn check_version(expected: Option<&str>, data: &[u8], kind: &str) -> Result<()> {
    use sha2::{Digest, Sha256};
    if let Some(expected) = expected {
        ensure!(
            format!("{:x}", Sha256::digest(data)) == expected,
            "{kind} changed"
        );
    }
    Ok(())
}

impl Plan {
    fn load(name: &str, mut config: RestConfig) -> Result<Self> {
        // Parse YAML mappings before IndexMap so duplicate keys are rejected.
        let bytes = std::fs::read(&config.manifest)?;
        check_version(config.version.as_deref(), &bytes, "manifest")?;
        if config.mounted {
            let registry: Value = serde_json::from_slice(&bytes)?;
            let name = if let Some(owner) = registry["ownerSchema"].as_str() {
                let (prefix, token) = name.split_once('.').context("missing mount owner")?;
                ensure!(prefix == owner, "foreign REST mount");
                token
            } else {
                name
            };
            let (schema, table) = name.split_once('.').context("expected schema.table")?;
            let (connection, entry) = registry["rest"]
                .as_object()
                .context("missing REST mounts")?
                .iter()
                .find(|(_, b)| b["schema"] == schema)
                .context("unknown REST mount")?;
            // No snapshot in dbt. Bind types without using an author's prefill.
            let expected = config.approvals.get(connection).cloned();
            let origin = if let Some(hash) = &expected {
                ensure!(rest_config::identifier(connection), "invalid connection");
                let path = config
                    .secret
                    .as_ref()
                    .context("missing approvals")?
                    .join(format!("{connection}.json"));
                let (grant, current) = rest_config::Grant::read(
                    &path,
                    entry["revision"].as_str().context("revision")?,
                )?
                .context("approval revoked")?;
                ensure!(hash == &current, "approval changed");
                config.secret = Some(path);
                config.credential = Some(current);
                review::target(
                    grant
                        .origin
                        .strip_prefix("https://")
                        .context("invalid domain")?,
                )?
            } else {
                "https://offline.invalid".into()
            };
            let spec = review::manifest(&entry["spec"], &origin)?;
            let mut plan = Self::from_manifest(table, spec, config)?;
            plan.offline = expected.is_none();
            return Ok(plan);
        }
        let yaml: serde_yaml_ng::Value = serde_yaml_ng::from_slice(&bytes)?;
        Self::from_manifest(name, serde_yaml_ng::from_value(yaml)?, config)
    }

    fn from_manifest(name: &str, mut manifest: Manifest, config: RestConfig) -> Result<Self> {
        let table = manifest
            .tables
            .swap_remove(name)
            .context("unknown REST table")?;
        let base = manifest.base_url.trim_end_matches('/').to_owned();
        let url = Url::parse(&base)?;
        ensure!(
            matches!(url.scheme(), "http" | "https")
                && url.host().is_some()
                && url.username().is_empty()
                && url.password().is_none()
                && url.query().is_none()
                && url.fragment().is_none(),
            "invalid base_url"
        );
        let mut names = HashSet::new();
        ensure!(!table.columns.is_empty(), "empty columns");
        for name in table.columns.keys() {
            ensure!(
                !name.is_empty() && names.insert(name.to_ascii_lowercase()),
                "invalid or duplicate column"
            );
        }
        let list = &table.list;
        ensure!(
            list.path.starts_with('/') && !list.path.contains('#'),
            "invalid list path"
        );
        let mut params: HashSet<_> = Url::parse(&format!("{base}{}", list.path))?
            .query_pairs()
            .map(|(k, _)| k.into_owned())
            .collect();
        for (key, filter) in &list.filters {
            let column = table
                .columns
                .get(key)
                .with_context(|| format!("unknown filter {key}"))?;
            ensure!(
                matches!(column.kind(), Kind::Bigint | Kind::Varchar),
                "unsupported filter type"
            );
            ensure!(!filter.is_empty(), "empty filter");
            for (op, parameter) in filter {
                ensure!(
                    *op == Op::Eq || matches!(column.kind(), Kind::Bigint),
                    "range filter requires BIGINT"
                );
                ensure!(
                    !parameter.is_empty() && params.insert(parameter.clone()),
                    "invalid or duplicate query parameter"
                );
            }
        }
        if let Some(page) = &list.pagination {
            let mut add = |name: &str| !name.is_empty() && params.insert(name.to_owned());
            match page {
                Pagination::Cursor { parameter, next } => {
                    ensure!(!next.is_empty() && add(parameter), "invalid cursor mapping");
                }
                Pagination::Number {
                    parameter,
                    size_parameter,
                    size,
                    ..
                } => {
                    ensure!(
                        *size > 0 && add(parameter) && add(size_parameter),
                        "invalid pagination"
                    );
                }
            }
        }
        if let Some(get) = &table.get {
            ensure!(
                matches!(
                    table.columns.get("id").map(Column::kind),
                    Some(Kind::Bigint)
                ) && get.path.starts_with('/')
                    && get.path.contains("{id}")
                    && !get.path.contains('#')
                    && matches!(get.not_found, None | Some(404)),
                "get requires BIGINT id and /path/{{id}}"
            );
        }
        ensure!(
            manifest.cache_ttl_seconds.unwrap_or_default() <= 3600,
            "invalid cache_ttl_seconds"
        );
        let policy = http::Policy::new(
            manifest.retries,
            manifest.requests_per_second,
            manifest.auth,
            config,
        )?;
        Ok(Self {
            base,
            offline: false,
            policy,
            table,
        })
    }
}

struct Scan {
    table: Table,
    client: http::Requester,
    pages: usize,
    offset: u64,
    url: Url,
    detail: Option<i64>,
    seen: HashSet<String>,
    cursor: Option<String>,
    done: bool,
    rows: std::vec::IntoIter<Value>,
    cells: Vec<Option<String>>,
}

impl Scan {
    fn new(plan: &Plan, predicates: &[(usize, Op, String)]) -> Result<Self> {
        ensure!(!plan.offline, "REST connection requires approval");
        let table = plan.table.clone();
        let mut url = Url::parse(&format!("{}{}", plan.base, table.list.path))?;
        let mut detail = None;
        for (index, op, value) in predicates {
            let (name, _) = table
                .columns
                .get_index(*index)
                .context("invalid filter column")?;
            if let (Some(get), "id", Op::Eq) = (&table.get, name.as_str(), *op) {
                let key = value.parse::<i64>()?;
                url = Url::parse(&format!(
                    "{}{}",
                    plan.base,
                    get.path.replace("{id}", &key.to_string())
                ))?;
                detail = Some(key);
                break;
            }
            if let Some(parameter) = table.list.filters.get(name).and_then(|f| f.get(op)) {
                url.query_pairs_mut().append_pair(parameter, value);
            }
        }
        let client = http::Requester::new(plan.policy.clone(), &url)?;
        Ok(Self {
            table,
            client,
            pages: 0,
            offset: 0,
            url,
            detail,
            seen: HashSet::new(),
            cursor: None,
            done: false,
            rows: Vec::new().into_iter(),
            cells: Vec::new(),
        })
    }

    fn page_url(&self) -> Result<Url> {
        ensure!(self.pages < MAX_PAGES, "page limit exceeded");
        let mut url = self.url.clone();
        let list = &self.table.list;
        if self.detail.is_none() {
            match &list.pagination {
                Some(Pagination::Number {
                    kind,
                    parameter,
                    start,
                    size,
                    size_parameter,
                    ..
                }) => {
                    let step = match kind {
                        PageKind::Offset => self.offset,
                        PageKind::Page => self.pages as u64,
                    };
                    let pos = start.checked_add(step).context("pagination overflow")?;
                    url.query_pairs_mut()
                        .append_pair(parameter, &pos.to_string())
                        .append_pair(size_parameter, &size.to_string());
                }
                Some(Pagination::Cursor { parameter, .. }) => {
                    if let Some(cursor) = &self.cursor {
                        url.query_pairs_mut().append_pair(parameter, cursor);
                    }
                }
                None => {}
            }
        }
        Ok(url)
    }

    fn page(&mut self) -> Result<()> {
        let (status, bytes) = self.client.get(self.page_url()?)?;
        self.consume(status, bytes)
    }

    fn consume(&mut self, status: reqwest::StatusCode, bytes: Vec<u8>) -> Result<()> {
        let list = &self.table.list;
        self.pages += 1;
        let get = self.table.get.as_ref().filter(|_| self.detail.is_some());
        self.done = true;
        if get.and_then(|g| g.not_found) == Some(status.as_u16()) {
            return Ok(());
        }
        ensure!(status.as_u16() == 200, "HTTP {status}");
        ensure!(bytes.len() as u64 <= MAX_BYTES, "page too large");
        let body: Value = serde_json::from_slice(&bytes)?;
        self.client.check_response(&body)?;
        let rows = if let Some(get) = get {
            vec![lookup(&body, &get.records)
                .context("missing detail records")?
                .clone()]
        } else {
            let rows = lookup(&body, &list.records)
                .and_then(Value::as_array)
                .context("expected records array")?;
            if let Some(Pagination::Number { size, stop, .. }) = &list.pagination {
                ensure!(rows.len() <= *size, "response exceeds requested size");
                self.done = match stop {
                    Stop::Short => rows.len() < *size,
                    Stop::Empty => rows.is_empty(),
                };
                self.offset = self
                    .offset
                    .checked_add(rows.len() as u64)
                    .context("offset overflow")?;
            }
            if let Some(Pagination::Cursor { next, .. }) = &list.pagination {
                match lookup(&body, next).context("missing cursor")? {
                    Value::Null => (),
                    Value::String(token) if !token.is_empty() => {
                        ensure!(self.seen.insert(token.clone()), "repeated cursor");
                        self.cursor = Some(token.clone());
                        self.done = false;
                    }
                    _ => bail!("expected nonempty string cursor or null"),
                }
            }
            rows.clone()
        };
        self.rows = rows.into_iter();
        Ok(())
    }

    // Never return an empty chunk for a non-terminal empty page.
    fn next(&mut self, capacity: usize) -> Result<usize> {
        self.cells.clear();
        while self.rows.len() == 0 && !self.done {
            self.page()?;
        }
        for row in self.rows.by_ref().take(capacity) {
            ensure!(row.is_object(), "expected record object");
            for (name, col) in &self.table.columns {
                let cell = col.read(name, &row)?;
                if name == "id" && self.table.get.is_some() {
                    if let Some(expected) = self.detail {
                        ensure!(
                            cell.as_deref() == Some(expected.to_string().as_str()),
                            "unexpected detail id"
                        );
                    } else {
                        ensure!(cell.is_some(), "missing id on list record");
                    }
                }
                self.cells.push(cell);
            }
        }
        Ok(self.cells.len() / self.table.columns.len())
    }
}
