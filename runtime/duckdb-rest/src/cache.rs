//! Optional cache in the long-lived NDC process. Never share results across
//! resources, projections, credentials, or revisions of the journal.
use anyhow::{ensure, Result};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs,
    os::unix::fs::MetadataExt,
    path::Path,
    sync::{LazyLock, Mutex},
    time::{Duration, Instant},
};

type Key = [u8; 32];
type Entries = HashMap<Key, (Instant, Vec<u8>)>;
static CACHE: LazyLock<Mutex<Entries>> = LazyLock::new(Default::default);

pub struct Ticket {
    key: Key,
    ttl: Duration,
}

impl Ticket {
    // Call while holding the same shared lock used for the query.
    pub fn for_mounts(
        version: &str,
        mount_count: usize,
        seconds: u64,
        grants: &std::collections::BTreeMap<String, String>,
        db: Option<&Path>,
        sql: &str,
        revision: u64,
    ) -> Result<Option<Self>> {
        // Queries can join arbitrary views and touch any combination of mounts.
        if seconds == 0 || mount_count == 0 || grants.len() != mount_count {
            return Ok(None);
        }
        let mut hash = Sha256::new();
        hash.update(serde_json::to_vec(&(version, grants, sql, revision))?);
        ensure!(seconds <= 3600, "invalid cache_ttl_seconds");
        if let Some(path) = db {
            if path.with_extension("duckdb.wal").try_exists()? {
                return Ok(None);
            }
            let m = fs::metadata(path)?;
            hash.update(Sha256::digest(path.as_os_str().as_encoded_bytes()));
            hash.update(m.ino().to_le_bytes());
            hash.update(m.len().to_le_bytes());
            for v in [m.mtime(), m.mtime_nsec(), m.ctime(), m.ctime_nsec()] {
                hash.update(v.to_le_bytes());
            }
        }
        Ok(Some(Self {
            key: hash.finalize().into(),
            ttl: Duration::from_secs(seconds),
        }))
    }

    pub fn get(&self) -> Option<Vec<u8>> {
        let mut entries = CACHE.lock().ok()?;
        let now = Instant::now();
        entries.retain(|_, (until, _)| *until > now);
        entries.get(&self.key).map(|(_, bytes)| bytes.clone())
    }

    pub fn insert(self, bytes: Vec<u8>) {
        if bytes.len() > 1024 * 1024 {
            return;
        }
        if let Ok(mut entries) = CACHE.lock() {
            if entries.len() >= 16 {
                if let Some((&first, _)) = entries.iter().min_by_key(|(_, (until, _))| *until) {
                    entries.remove(&first);
                }
            }
            entries.insert(self.key, (Instant::now() + self.ttl, bytes));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

    #[test]
    fn cached_joins_require_every_current_grant() {
        let grants = BTreeMap::from([
            ("north".into(), "a".to_string()),
            ("south".into(), "b".to_string()),
        ]);
        let versions = |keys: &BTreeMap<String, String>, rev| {
            Ticket::for_mounts("v1", 2, 60, keys, None, "join", rev).unwrap()
        };
        versions(&grants, 0)
            .unwrap()
            .insert(b"only for a and b".to_vec());
        assert_eq!(
            versions(&grants, 0).unwrap().get().unwrap(),
            b"only for a and b"
        );
        let mut changed = grants.clone();
        changed.insert("south".into(), "new".into());
        assert!(versions(&changed, 0).unwrap().get().is_none());
        assert!(versions(&grants, 1).unwrap().get().is_none());
        changed.remove("north");
        assert!(versions(&changed, 0).is_none());
        assert!(Ticket::for_mounts("v1", 2, 0, &grants, None, "join", 0)
            .unwrap()
            .is_none());
    }
}
