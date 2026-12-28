//! Narrow RAII wrappers around the pinned DuckDB C SDK. Each operation owns
//! its connection. Only the database handle and interrupt may cross threads.
use super::rest_config::RestConfig;
use anyhow::{ensure, Context, Result};
use std::{
    ffi::{CStr, CString},
    path::Path,
    ptr::null_mut,
    sync::{Arc, Mutex},
};

#[allow(
    non_camel_case_types,
    non_upper_case_globals,
    non_snake_case,
    dead_code,
    clippy::all
)]
mod sys {
    include!(concat!(env!("OUT_DIR"), "/engine.rs"));
}
use sys::*;

macro_rules! handle {
    ($name:ident,$ty:ty,$release:ident) => {
        struct $name($ty);
        impl Drop for $name {
            fn drop(&mut self) {
                unsafe { $release(&mut self.0) }
            }
        }
    };
}
handle!(Config, duckdb_config, duckdb_destroy_config);
handle!(Database, duckdb_database, duckdb_close);
handle!(Connection, duckdb_connection, duckdb_disconnect);
handle!(Prepared, duckdb_prepared_statement, duckdb_destroy_prepare);
handle!(Rows, duckdb_result, duckdb_destroy_result);
handle!(Chunk, duckdb_data_chunk, duckdb_destroy_data_chunk);

// DuckDB allows multiple connections to the same database. We never
// expose a connection to another query or close a live database.
unsafe impl Send for Database {}
unsafe impl Sync for Database {}

pub struct Engine {
    database: Database,
}

impl Engine {
    pub fn open(path: Option<&Path>, read_only: bool, load_rest: bool) -> Result<Self> {
        let path = path
            .map(|p| CString::new(p.as_os_str().as_encoded_bytes()))
            .transpose()?;
        let mut db = Database(null_mut());
        unsafe {
            ensure!(
                CStr::from_ptr(duckdb_library_version()).to_bytes() == b"v2.0.1",
                "DuckDB 2.0.1 required"
            );
            let mut cfg = Config(null_mut());
            ensure!(duckdb_create_config(&mut cfg.0) == 0, "DuckDB config");
            let set = |key: &CStr, value: &CStr| -> Result<()> {
                ensure!(
                    duckdb_set_config(cfg.0, key.as_ptr(), value.as_ptr()) == 0,
                    "DuckDB setting failed"
                );
                Ok(())
            };
            if read_only {
                set(c"access_mode", c"READ_ONLY")?;
            }
            if load_rest {
                set(c"allow_unsigned_extensions", c"true")?;
            }
            let mut error = null_mut();
            let rc = duckdb_open_ext(
                path.as_ref().map_or(std::ptr::null(), |p| p.as_ptr()),
                &mut db.0,
                cfg.0,
                &mut error,
            );
            if !error.is_null() {
                duckdb_free(error.cast());
            }
            ensure!(rc == 0, "cannot open DuckDB database");
        }
        let engine = Self { database: db };
        let conn = engine.connect()?;
        if load_rest {
            let extension = std::env::current_exe()?
                .ancestors()
                .nth(2)
                .context("missing extension directory")?
                .join("rest.duckdb_extension");
            let path = extension.display().to_string().replace('\'', "''");
            // An empty option falls back to CLI environment variables. A non-empty
            // null denies scans until this connection receives its own snapshot.
            conn.exec(&format!(
                "LOAD '{path}'; SET GLOBAL datapath_rest='null'; SET allowed_configs=['datapath_rest']"
            ))?;
        }
        conn.exec("SET enable_external_access=false; SET lock_configuration=true")?;
        drop(conn);
        Ok(engine)
    }
    pub fn connect(&self) -> Result<Session<'_>> {
        let mut conn = Connection(null_mut());
        ensure!(
            unsafe { duckdb_connect(self.database.0, &mut conn.0) } == 0,
            "DuckDB connection"
        );
        Ok(Session {
            conn,
            _engine: self,
        })
    }
}

// Safety: DuckDB explicitly permits duckdb_interrupt from a second thread.
// The mutex protects the pointer from disconnect until interrupt returns.
struct InterruptTarget(duckdb_connection);
unsafe impl Send for InterruptTarget {}
#[derive(Clone, Default)]
pub struct Cancel(Arc<Mutex<Progress>>);
#[derive(Default)]
struct Progress {
    interrupted: bool,
    target: Option<InterruptTarget>,
}

pub struct InterruptOnDrop(pub Cancel);
impl Drop for InterruptOnDrop {
    fn drop(&mut self) {
        self.0.interrupt();
    }
}
impl Cancel {
    pub fn check(&self) -> Result<()> {
        ensure!(
            !self.0.lock().unwrap().interrupted,
            "cancelled DuckDB query"
        );
        Ok(())
    }
    pub fn interrupt(&self) {
        let mut state = self.0.lock().unwrap();
        state.interrupted = true;
        if let Some(target) = state.target.as_ref() {
            unsafe { duckdb_interrupt(target.0) }
        }
    }
}
struct Clear<'a>(&'a Cancel);
impl Drop for Clear<'_> {
    fn drop(&mut self) {
        self.0 .0.lock().unwrap().target.take();
    }
}

pub struct Session<'a> {
    conn: Connection,
    _engine: &'a Engine,
}

impl Prepared {
    fn bind(&self, values: &[serde_json::Value]) -> Result<()> {
        use serde_json::Value;
        unsafe {
            for (index, value) in values.iter().enumerate() {
                let i = (index + 1) as idx_t;
                let rc = match value {
                    Value::Null => duckdb_bind_null(self.0, i),
                    Value::Bool(v) => duckdb_bind_int64(self.0, i, i64::from(*v)),
                    Value::Number(v) => match v.as_i64() {
                        Some(n) => duckdb_bind_int64(self.0, i, n),
                        None => {
                            duckdb_bind_double(self.0, i, v.as_f64().context("invalid number")?)
                        }
                    },
                    _ => {
                        let json;
                        let s = if let Some(text) = value.as_str() {
                            text
                        } else {
                            json = value.to_string();
                            &json
                        };
                        duckdb_bind_varchar_length(self.0, i, s.as_ptr().cast(), s.len() as idx_t)
                    }
                };
                ensure!(rc == 0, "DuckDB parameter failed");
            }
        }
        Ok(())
    }
}

impl Session<'_> {
    pub fn configure_rest(&self, config: &RestConfig) -> Result<()> {
        let options = serde_json::to_string(config)?.replace('\'', "''");
        self.exec(&format!("SET SESSION datapath_rest='{options}'"))
    }

    pub fn exec(&self, sql: &str) -> Result<()> {
        let sql = CString::new(sql)?;
        let mut rows = Rows(unsafe { std::mem::zeroed() });
        ensure!(
            unsafe { duckdb_query(self.conn.0, sql.as_ptr(), &mut rows.0) } == 0,
            "DuckDB statement failed"
        );
        Ok(())
    }

    pub fn read(&self, sql: &str, cancel: &Cancel) -> Result<Vec<u8>> {
        self.read_bound(sql, &[], cancel)
    }

    pub fn read_bound(
        &self,
        sql: &str,
        params: &[serde_json::Value],
        cancel: &Cancel,
    ) -> Result<Vec<u8>> {
        {
            let mut state = cancel.0.lock().unwrap();
            ensure!(!state.interrupted, "cancelled DuckDB query");
            state.target = Some(InterruptTarget(self.conn.0));
        }
        let _clear = Clear(cancel);
        self.exec("BEGIN TRANSACTION READ ONLY")?;
        let result = match self.rows(sql, params) {
            Ok(bytes) => bytes,
            Err(error) => {
                self.exec("ROLLBACK")?;
                return Err(error);
            }
        };
        self.exec("COMMIT")?;
        Ok(result)
    }

    // Only the service builds SQL. Encode one non-null struct per row in
    // DuckDB and cap the streamed JSON before deserialization.
    fn rows(&self, sql: &str, params: &[serde_json::Value]) -> Result<Vec<u8>> {
        let sql = CString::new(format!(
            r#"SELECT to_json("$row")::VARCHAR FROM ({sql}) AS "$row""#
        ))?;
        let mut bytes = vec![b'['];
        unsafe {
            let mut stmt = Prepared(null_mut());
            ensure!(
                duckdb_prepare(self.conn.0, sql.as_ptr(), &mut stmt.0) == 0,
                "DuckDB prepare failed"
            );
            stmt.bind(params)?;
            let mut rows = Rows(std::mem::zeroed());
            ensure!(
                duckdb_execute_prepared_streaming(stmt.0, &mut rows.0) == 0,
                "DuckDB read failed"
            );
            loop {
                let chunk = Chunk(duckdb_fetch_chunk(rows.0));
                if chunk.0.is_null() {
                    break;
                }
                let n = duckdb_data_chunk_get_size(chunk.0);
                if n == 0 {
                    continue;
                }
                let data = duckdb_vector_get_data(duckdb_data_chunk_get_vector(chunk.0, 0))
                    .cast::<duckdb_string_t>();
                ensure!(!data.is_null(), "missing JSON vector");
                for i in 0..n {
                    let mut cell = *data.add(i as usize);
                    let len = duckdb_string_t_length(cell) as usize;
                    ensure!(
                        len > 0 && bytes.len() + len + 2 <= 16 * 1024 * 1024,
                        "DuckDB result exceeds 16 MiB"
                    );
                    if bytes.len() > 1 {
                        bytes.push(b',');
                    }
                    let ptr = duckdb_string_t_data(&mut cell);
                    ensure!(!ptr.is_null(), "missing JSON row");
                    bytes.extend_from_slice(std::slice::from_raw_parts(ptr.cast(), len));
                }
            }
            ensure!(
                duckdb_result_error(&mut rows.0).is_null(),
                "incomplete DuckDB read"
            );
        }
        bytes.push(b']');
        Ok(bytes)
    }
}

pub struct Insert<'a> {
    pub schema: &'a str,
    pub table: &'a str,
    pub columns: &'a [String],
    pub values: &'a [serde_json::Value],
}

impl Session<'_> {
    // All inserts in a submission belong to the same database. We bind
    // values independently of SQL text, including strings with embedded NUL.
    pub fn append(&self, batch: &[Insert<'_>]) -> Result<()> {
        ensure!(!batch.is_empty(), "empty journal batch");
        self.exec("BEGIN TRANSACTION")?;
        for entry in batch {
            if let Err(error) = self.insert(entry) {
                self.exec("ROLLBACK")?;
                return Err(error);
            }
        }
        self.exec("COMMIT")
    }

    fn insert(&self, row: &Insert<'_>) -> Result<()> {
        ensure!(
            super::identifier(row.schema)
                && super::identifier(row.table)
                && row.columns.iter().all(|c| super::identifier(c))
                && !row.columns.is_empty()
                && row.columns.len() == row.values.len(),
            "invalid journal columns"
        );
        let sql = CString::new(format!(
            "INSERT INTO \"{}\".\"{}\" (\"{}\") VALUES ({})",
            row.schema,
            row.table,
            row.columns.join("\",\""),
            vec!["?"; row.columns.len()].join(",")
        ))?;
        unsafe {
            let mut stmt = Prepared(null_mut());
            ensure!(
                duckdb_prepare(self.conn.0, sql.as_ptr(), &mut stmt.0) == 0,
                "journal prepare failed"
            );
            stmt.bind(row.values)?;
            let mut rows = Rows(std::mem::zeroed());
            ensure!(
                duckdb_execute_prepared(stmt.0, &mut rows.0) == 0,
                "journal insert failed"
            );
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn cancellation_before_read_is_sticky() -> Result<()> {
        let engine = Engine::open(None, false, false)?;
        let cancel = Cancel::default();
        cancel.interrupt();
        assert!(engine.connect()?.read("SELECT 1", &cancel).is_err());
        Ok(())
    }

    #[test]
    fn projection_named_like_row_alias() -> Result<()> {
        let engine = Engine::open(None, false, false)?;
        let bytes = engine
            .connect()?
            .read("SELECT 1 AS t, 2 AS x", &Cancel::default())?;
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&bytes)?,
            json!([{"t":1,"x":2}])
        );
        Ok(())
    }

    #[test]
    fn concurrent_connections_and_atomic_append() -> Result<()> {
        let engine = Engine::open(None, false, false)?;
        let reader = engine.connect()?;
        reader.exec(
            "CREATE TABLE edits(id VARCHAR, flag INTEGER CHECK(flag>=0)); CREATE SEQUENCE rev;",
        )?;
        let id = "quote'\n\0?; 😃";
        let columns = vec![String::from("id"), String::from("flag")];
        let values = vec![json!(id), json!(1)];
        let inputs = |flag| vec![json!(id), json!(flag)];
        let append = |flag| {
            engine.connect()?.append(&[
                Insert {
                    schema: "main",
                    table: "edits",
                    columns: &columns,
                    values: &values,
                },
                Insert {
                    schema: "main",
                    table: "edits",
                    columns: &columns,
                    values: &inputs(flag),
                },
            ])
        };
        assert!(append(-1).is_err());
        assert_eq!(
            reader.read("SELECT * FROM edits", &Cancel::default())?,
            b"[]"
        );
        reader.exec("BEGIN TRANSACTION READ ONLY; SELECT * FROM edits")?;
        append(2)?;
        assert_eq!(reader.rows("SELECT * FROM edits", &[])?, b"[]");
        reader.exec("COMMIT")?;
        let result = reader.read("SELECT * FROM edits ORDER BY flag", &Cancel::default())?;
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&result)?,
            json!([{"id":id,"flag":1},{"id":id,"flag":2}])
        );
        assert!(reader
            .read("SELECT nextval('rev') AS id", &Cancel::default())
            .is_err());
        reader.read("SELECT 1", &Cancel::default())?;
        Ok(())
    }
}
