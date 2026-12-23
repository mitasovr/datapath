mod ffi;

use anyhow::{bail, ensure, Context, Result};
use indexmap::IndexMap;
use reqwest::{blocking::Client, redirect::Policy, Url};
use serde::Deserialize;
use serde_json::Value;
use std::{collections::HashSet, io::Read, time::Duration};

const MAX_PAGES: usize = 100;
const MAX_BYTES: u64 = 8 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    base_url: String,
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

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Filter {
    eq: String,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Get {
    path: String,
    #[serde(default)]
    records: String,
    not_found: Option<u16>,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Pagination {
    parameter: String,
    next: String,
}

fn lookup<'a>(value: &'a Value, path: &str) -> Option<&'a Value> {
    if path.is_empty() {
        return Some(value);
    }
    path.split('.').try_fold(value, |v, key| v.get(key))
}

struct Plan {
    base: String,
    table: Table,
}

impl Plan {
    fn load(name: &str) -> Result<Self> {
        let file =
            std::env::var("REST_MANIFEST").context("set REST_MANIFEST to a trusted YAML file")?;
        // Parse YAML mappings before IndexMap so duplicate keys are rejected.
        let yaml: serde_yaml_ng::Value = serde_yaml_ng::from_slice(&std::fs::read(file)?)?;
        let mut manifest: Manifest = serde_yaml_ng::from_value(yaml)?;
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
            ensure!(
                !filter.eq.is_empty() && params.insert(filter.eq.clone()),
                "invalid or duplicate query parameter"
            );
        }
        if let Some(page) = &list.pagination {
            ensure!(
                !page.next.is_empty()
                    && !page.parameter.is_empty()
                    && params.insert(page.parameter.clone()),
                "invalid cursor mapping"
            );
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
        Ok(Self { base, table })
    }
}

struct Scan {
    table: Table,
    client: Client,
    url: Url,
    detail: Option<i64>,
    seen: HashSet<String>,
    cursor: Option<String>,
    done: bool,
    rows: std::vec::IntoIter<Value>,
    cells: Vec<Option<String>>,
}

impl Scan {
    fn new(plan: &Plan, predicates: &[(usize, String)]) -> Result<Self> {
        let table = plan.table.clone();
        let mut url = Url::parse(&format!("{}{}", plan.base, table.list.path))?;
        let mut detail = None;
        for (index, value) in predicates {
            let (name, _) = table
                .columns
                .get_index(*index)
                .context("invalid filter column")?;
            if let (Some(get), "id") = (&table.get, name.as_str()) {
                let key = value.parse::<i64>()?;
                url = Url::parse(&format!(
                    "{}{}",
                    plan.base,
                    get.path.replace("{id}", &key.to_string())
                ))?;
                detail = Some(key);
                break;
            }
            if let Some(filter) = table.list.filters.get(name) {
                url.query_pairs_mut().append_pair(&filter.eq, value);
            }
        }
        let client = Client::builder()
            .redirect(Policy::none())
            .timeout(Duration::from_secs(15))
            .user_agent("datapath-rest/0.1")
            .build()?;
        Ok(Self {
            table,
            client,
            url,
            detail,
            seen: HashSet::new(),
            cursor: None,
            done: false,
            rows: Vec::new().into_iter(),
            cells: Vec::new(),
        })
    }

    fn page(&mut self) -> Result<()> {
        ensure!(self.seen.len() < MAX_PAGES, "page limit exceeded");
        let mut url = self.url.clone();
        let list = &self.table.list;
        if let (Some(page), Some(cursor)) = (&list.pagination, self.cursor.take()) {
            url.query_pairs_mut().append_pair(&page.parameter, &cursor);
        }
        let response = self.client.get(url).send().map_err(|e| e.without_url())?;
        let status = response.status();
        let get = self.table.get.as_ref().filter(|_| self.detail.is_some());
        self.done = true;
        if get.and_then(|g| g.not_found) == Some(status.as_u16()) {
            return Ok(());
        }
        ensure!(status.as_u16() == 200, "HTTP {status}");
        let mut bytes = vec![];
        response.take(MAX_BYTES + 1).read_to_end(&mut bytes)?;
        ensure!(bytes.len() as u64 <= MAX_BYTES, "page too large");
        let body: Value = serde_json::from_slice(&bytes)?;
        let rows = if let Some(get) = get {
            vec![lookup(&body, &get.records)
                .context("missing detail records")?
                .clone()]
        } else {
            let rows = lookup(&body, &list.records)
                .and_then(Value::as_array)
                .context("expected records array")?;
            if let Some(page) = &list.pagination {
                match lookup(&body, &page.next).context("missing cursor")? {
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
