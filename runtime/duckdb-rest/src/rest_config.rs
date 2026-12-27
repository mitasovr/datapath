use serde::{Deserialize, Serialize};
use std::path::PathBuf;

// A snapshot of paths and expected versions, never the secret value.
#[derive(Clone, Deserialize, Serialize, Default, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct RestConfig {
    pub manifest: PathBuf,
    #[serde(default)]
    pub mounted: bool,
    #[serde(default)]
    pub approvals: std::collections::BTreeMap<String, String>,
    pub secret: Option<PathBuf>,
    pub version: Option<String>,
    pub credential: Option<String>,
}

use anyhow::{ensure, Context, Result};
use sha2::{Digest, Sha256};
use std::fs;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Grant {
    pub origin: String,
    pub token: String,
    pub revision: String,
    pub nonce: String,
}

impl Grant {
    pub fn read(path: &std::path::Path, revision: &str) -> Result<Option<(Self, String)>> {
        let meta = match fs::symlink_metadata(path) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            other => other?,
        };
        use std::os::unix::fs::PermissionsExt;
        ensure!(
            meta.is_file() && meta.permissions().mode() & 0o077 == 0 && meta.len() <= 65536,
            "invalid approval file"
        );
        let bytes = fs::read(path)?;
        let grant: Self =
            serde_json::from_slice(&bytes).map_err(|_| anyhow::anyhow!("invalid approval"))?;
        Ok((grant.revision == revision).then(|| (grant, format!("{:x}", Sha256::digest(&bytes)))))
    }
}

pub fn identifier(s: &str) -> bool {
    !s.is_empty()
        && s.bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
}

impl RestConfig {
    // The owner snapshots the full set because a SQL view may join several mounts.
    pub fn snapshot(&mut self) -> Result<(usize, u64)> {
        let bytes = fs::read(&self.manifest)?;
        self.mounted = true;
        self.version = Some(format!("{:x}", Sha256::digest(&bytes)));
        self.approvals.clear();
        let registry: serde_json::Value = serde_json::from_slice(&bytes)?;
        let entries = registry["rest"].as_object().context("missing mounts")?;
        let root = self
            .secret
            .as_ref()
            .context("missing approvals directory")?;
        let mut ttl = 3600;
        for (name, entry) in entries {
            ensure!(identifier(name), "invalid connection");
            ttl = ttl.min(
                entry["spec"]["cache_ttl_seconds"]
                    .as_u64()
                    .unwrap_or_default(),
            );
            let revision = entry["revision"].as_str().context("revision")?;
            if let Some((_, hash)) = Grant::read(&root.join(format!("{name}.json")), revision)? {
                self.approvals.insert(name.clone(), hash);
            }
        }
        Ok((entries.len(), ttl))
    }
}
