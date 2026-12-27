//! Generate a reviewable REST columns fragment from an explicit JSON sample.
//! Binding a table always uses declared columns and never fetches a sample.
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, HashSet};
use std::io::{self, Read};

type Fields = BTreeMap<String, &'static str>;

fn observe(row: &Value, parent: &str, fields: &mut Fields) -> Result<()> {
    for (name, value) in row.as_object().context("expected sample object")? {
        ensure!(
            !name.is_empty() && !name.contains('.'),
            "unsupported field path"
        );
        let path = if parent.is_empty() {
            name.clone()
        } else {
            format!("{parent}.{name}")
        };
        let incoming = match value {
            Value::Null => "",
            Value::Bool(_) => "BOOLEAN",
            Value::String(_) => "VARCHAR",
            Value::Number(n) if n.is_i64() => {
                if n.as_i64().unwrap().unsigned_abs() > 1 << 53 {
                    "large_int"
                } else {
                    "BIGINT"
                }
            }
            Value::Number(n) if n.is_f64() && n.as_f64().unwrap().abs() < (1u64 << 53) as f64 => {
                "DOUBLE"
            }
            Value::Object(_) => {
                observe(value, &path, fields)?;
                "object"
            }
            _ => bail!("unsupported sample type at {path}"),
        };
        let kind = fields.entry(path.clone()).or_insert(incoming);
        *kind = match (*kind, incoming) {
            ("", t) => t,
            (t, "") => t,
            ("BIGINT", "large_int") | ("large_int", "BIGINT") => "large_int",
            ("BIGINT", "DOUBLE") | ("DOUBLE", "BIGINT") => "DOUBLE",
            (a, b) if a == b => a,
            _ => bail!("mixed sample types at {path}"),
        };
    }
    Ok(())
}

pub fn from_stdin(records: String) -> Result<()> {
    let mut bytes = vec![];
    const MAX: u64 = 8 * 1024 * 1024;
    io::stdin().take(MAX + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() as u64 <= MAX, "sample exceeds 8 MiB");
    let sample: Value = serde_json::from_slice(&bytes)?;
    let mut rows = &sample;
    if !records.is_empty() {
        for key in records.split('.') {
            rows = rows.get(key).context("missing sample records")?;
        }
    }
    let mut fields = Fields::new();
    for row in rows.as_array().context("expected an array")? {
        observe(row, "", &mut fields)?;
    }
    let mut names = HashSet::new();
    let mut columns = Map::new();
    for (path, kind) in fields {
        if kind == "object" {
            continue;
        }
        ensure!(
            !kind.is_empty(),
            "only nulls at {path}, declare the type explicitly"
        );
        let kind = if kind == "large_int" { "BIGINT" } else { kind };
        let name = path.replace('.', "_");
        ensure!(
            names.insert(name.to_ascii_lowercase()),
            "conflicting column {name}"
        );
        let column = if name == path {
            json!(kind)
        } else {
            json!({"type":kind,"path":path})
        };
        columns.insert(name, column);
    }
    ensure!(!columns.is_empty(), "no scalar fields in sample");
    println!("{}", json!({"columns":columns}));
    Ok(())
}
