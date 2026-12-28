//! Share one instance for overlapping operations. The last lease closes
//! DuckDB before releasing the file lock to offline dbt and backups.
use super::{cache, engine::Engine, rest_config::RestConfig, Resource, Source};
use anyhow::{ensure, Result};
use std::{
    collections::HashMap,
    fs,
    path::PathBuf,
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, LazyLock, Mutex,
    },
    time::{Duration, Instant},
};

#[derive(Default)]
struct Slot {
    active: Mutex<Option<Arc<Engine>>>,
    writer: Mutex<()>,
    revision: AtomicU64,
}

// Only trusted registry paths can create an entry. Idle slots hold no files.
static SLOTS: LazyLock<Mutex<HashMap<PathBuf, Arc<Slot>>>> = LazyLock::new(Default::default);

pub struct Lease {
    slot: Arc<Slot>,
    engine: Option<Arc<Engine>>,
    rest: Option<RestConfig>,
    _lock: Option<fs::File>,
}

impl Drop for Lease {
    fn drop(&mut self) {
        let mut active = self.slot.active.lock().unwrap();
        drop(self.engine.take());
        if active.as_ref().is_some_and(|db| Arc::strong_count(db) == 1) {
            active.take();
        }
    }
}

impl Lease {
    pub fn engine(&self) -> &Engine {
        self.engine.as_deref().unwrap()
    }

    pub fn session(&self) -> Result<super::engine::Session<'_>> {
        let session = self.engine().connect()?;
        if let Some(config) = &self.rest {
            session.configure_rest(config)?;
        }
        Ok(session)
    }

    pub fn append(&self, rows: &[super::engine::Insert<'_>]) -> Result<()> {
        let _writer = self.slot.writer.lock().unwrap();
        self.engine().connect()?.append(rows)?;
        // A slow read can finish after this commit. Its older cache key
        // remains unreachable even before the next checkpoint updates mtime.
        self.slot.revision.fetch_add(1, Ordering::SeqCst);
        Ok(())
    }

    pub fn acquire(
        resource: &Resource,
        query_key: Option<&str>,
    ) -> Result<(Self, Option<cache::Ticket>)> {
        let (path, manifest) = match &resource.source {
            Source::Rest(m) => (None, Some(m)),
            Source::File(p) => (Some(p), None),
            Source::Database { path, manifest, .. } => (Some(path), manifest.as_ref()),
        };
        let managed = matches!(resource.source, Source::Database { .. });
        let mut guard = None;
        let slot = if let Some(path) = path.filter(|_| managed) {
            let lock = fs::File::open(path.with_file_name(".lock"))?;
            let start = Instant::now();
            let timeout = Duration::from_secs(if query_key.is_some() { 5 } else { 31 });
            loop {
                match lock.try_lock_shared() {
                    Ok(()) => break,
                    Err(fs::TryLockError::WouldBlock) if start.elapsed() < timeout => {
                        std::thread::sleep(Duration::from_millis(25))
                    }
                    Err(err) => return Err(err.into()),
                }
            }
            ensure!(path.is_file() && !path.is_symlink(), "invalid database");
            guard = Some(lock);
            SLOTS
                .lock()
                .unwrap()
                .entry(path.clone())
                .or_default()
                .clone()
        } else {
            Arc::new(Slot::default())
        };

        let mut pending = None;
        let rest = if let Some(manifest) = manifest {
            let mut cfg = RestConfig {
                manifest: manifest.clone(),
                secret: resource.secret.clone(),
                ..Default::default()
            };
            if managed {
                let (count, ttl) = cfg.snapshot()?;
                if let Some(sql) = query_key {
                    pending = cache::Ticket::for_mounts(
                        cfg.version.as_deref().unwrap(),
                        count,
                        ttl,
                        &cfg.approvals,
                        path.map(|p| p.as_path()),
                        sql,
                        slot.revision.load(Ordering::SeqCst),
                    )?;
                }
            } else {
                cfg.secret = std::env::var_os("REST_SECRET_FILE").map(PathBuf::from);
                cfg.version = std::env::var("REST_MANIFEST_SHA256").ok();
                cfg.credential = std::env::var("REST_CREDENTIAL_SHA256").ok();
            }
            Some(cfg)
        } else {
            None
        };
        let engine = {
            let mut active = slot.active.lock().unwrap();
            if let Some(db) = active.as_ref() {
                db.clone()
            } else {
                let db = Arc::new(Engine::open(
                    path.map(|p| p.as_path()),
                    path.is_some() && !managed,
                    managed || rest.is_some(),
                )?);
                *active = Some(db.clone());
                db
            }
        };
        Ok((
            Self {
                slot,
                engine: Some(engine),
                rest,
                _lock: guard,
            },
            pending,
        ))
    }
}
