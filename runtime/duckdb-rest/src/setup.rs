//! Host-only setup. A preview is not an approval and test results are single use.
use anyhow::{ensure, Context, Result};
use axum::http::HeaderMap;
use std::{
    collections::HashMap,
    fs,
    io::Read,
    time::{Duration, Instant},
};

fn allowed(h: &HeaderMap) -> bool {
    // The ingress authenticates users. Some clients omit Fetch Metadata.
    let mut sites = h.get_all("sec-fetch-site").iter();
    h.get_all("content-type").iter().eq(["application/json"])
        && sites.next().is_none_or(|site| site == "same-origin")
        && sites.next().is_none()
}

fn random_id() -> Result<String> {
    let mut bytes = [0u8; 32];
    fs::File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

#[derive(Clone, PartialEq, Eq, Hash)]
struct Key {
    resource: String,
    name: String,
    revision: String,
}

#[derive(Clone)]
struct Pending {
    key: Key,
    domain: String,
    secret: String,
    started: Instant,
    sequence: u64,
}

impl Pending {
    fn new(resource: &str, name: &str, revision: &str, domain: &str, secret: &str) -> Self {
        Self {
            key: Key {
                resource: resource.into(),
                name: name.into(),
                revision: revision.into(),
            },
            domain: domain.into(),
            secret: secret.into(),
            started: Instant::now(),
            sequence: 0,
        }
    }
    fn valid(&self) -> bool {
        self.started.elapsed() < Duration::from_secs(300)
    }
}

#[derive(Default)]
struct Sessions {
    tickets: HashMap<String, (Pending, bool)>,
    generations: HashMap<Key, u64>,
}

impl Sessions {
    fn preview(
        &mut self,
        key: &Key,
        binding: &serde_json::Value,
        domain: &str,
        secret: &str,
    ) -> Result<serde_json::Value> {
        ensure!(binding["revision"] == key.revision, "changed connector");
        let entry = Pending::new(&key.resource, &key.name, &key.revision, domain, secret);
        let request =
            crate::review::Review::new(&binding["spec"], &entry.domain, &entry.secret)?.preview();
        Ok(serde_json::json!({"request":request,"ticket":self.issue(entry,false)?}))
    }
    fn complete(
        &mut self,
        entry: Pending,
        mut result: serde_json::Value,
    ) -> Result<serde_json::Value> {
        if result["ok"] == true {
            result["ticket"] = serde_json::Value::String(self.issue(entry, true)?);
        }
        Ok(result)
    }

    fn cancel(&mut self, key: &Key) {
        self.tickets
            .retain(|_, (entry, _)| entry.valid() && &entry.key != key);
        *self.generations.entry(key.clone()).or_default() += 1;
    }
    fn issue(&mut self, mut entry: Pending, checked: bool) -> Result<String> {
        if !checked {
            self.cancel(&entry.key);
            entry.sequence = self.generations[&entry.key];
        }
        ensure!(
            entry.valid()
                && entry.sequence
                    == self
                        .generations
                        .get(&entry.key)
                        .copied()
                        .unwrap_or_default(),
            "expired setup"
        );
        ensure!(self.tickets.len() < 128, "too many pending reviews");
        let id = random_id()?;
        self.tickets.insert(id.clone(), (entry, checked));
        Ok(id)
    }
    fn take(&mut self, id: &str, key: &Key, checked: bool) -> Result<Pending> {
        let (entry, state) = self.tickets.remove(id).context("invalid setup")?;
        ensure!(
            state == checked && &entry.key == key && entry.valid(),
            "invalid setup"
        );
        Ok(entry)
    }
}

use axum::{
    extract::{DefaultBodyLimit, State},
    http::StatusCode,
    routing::post,
    Json, Router,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};

trait Permissions: Send + Sync {
    fn domain(&self, key: &Key) -> Result<Option<String>>;
    fn grant(&self, entry: &Pending) -> Result<()>;
    fn revoke(&self, key: &Key) -> Result<()>;
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, tag = "action", rename_all = "snake_case")]
enum Request {
    List {
        resource: String,
    },
    Preview {
        resource: String,
        name: String,
        revision: String,
        domain: String,
        secret: String,
    },
    Test {
        resource: String,
        name: String,
        revision: String,
        ticket: String,
    },
    Cancel {
        resource: String,
        name: String,
        revision: String,
        ticket: String,
    },
    Activate {
        resource: String,
        name: String,
        revision: String,
        ticket: String,
    },
    Revoke {
        resource: String,
        name: String,
        revision: String,
    },
}

struct Backend {
    registry: std::path::PathBuf,
    sessions: Mutex<Sessions>,
    permissions: Box<dyn Permissions>,
    slots: Arc<tokio::sync::Semaphore>,
}

use crate::rest_config::{identifier, Grant};
use std::{io::Write, os::unix::fs::OpenOptionsExt, path::PathBuf};

struct Files(PathBuf);
impl Files {
    fn path(&self, key: &Key) -> Result<PathBuf> {
        ensure!(
            identifier(&key.resource) && identifier(&key.name),
            "invalid connection"
        );
        Ok(self
            .0
            .join(&key.resource)
            .join(format!("{}.json", key.name)))
    }
}
impl Permissions for Files {
    fn domain(&self, key: &Key) -> Result<Option<String>> {
        let Some((entry, _)) = Grant::read(&self.path(key)?, &key.revision)? else {
            return Ok(None);
        };
        let domain = entry
            .origin
            .strip_prefix("https://")
            .context("invalid domain")?;
        crate::review::target(domain)?;
        Ok(Some(domain.into()))
    }
    fn grant(&self, entry: &Pending) -> Result<()> {
        let path = self.path(&entry.key)?;
        let grant = Grant {
            origin: crate::review::target(&entry.domain)?,
            token: entry.secret.clone(),
            revision: entry.key.revision.clone(),
            nonce: random_id()?,
        };
        let tmp = path.with_extension(random_id()?);
        let mut file = fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&tmp)?;
        let result = (|| -> Result<()> {
            file.write_all(&serde_json::to_vec(&grant)?)?;
            file.sync_all()?;
            fs::rename(&tmp, path)?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(tmp);
        }
        result
    }
    fn revoke(&self, key: &Key) -> Result<()> {
        match fs::remove_file(self.path(key)?) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            result => Ok(result?),
        }
    }
}

pub fn router(registry: PathBuf, root: PathBuf) -> Router {
    Backend::new(registry, Files(root)).router()
}

impl Backend {
    fn new(registry: std::path::PathBuf, permissions: impl Permissions + 'static) -> Self {
        Self {
            registry,
            sessions: Mutex::default(),
            permissions: Box::new(permissions),
            slots: Arc::new(tokio::sync::Semaphore::new(4)),
        }
    }
    fn router(self) -> Router {
        let app = Arc::new(self);
        let weak = Arc::downgrade(&app);
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_secs(30)).await;
                let Some(app) = weak.upgrade() else { break };
                if let Ok(mut s) = app.sessions.lock() {
                    s.tickets.retain(|_, (entry, _)| entry.valid());
                };
            }
        });
        Router::new()
            .route("/api/rest-connections", post(dispatch))
            .layer(DefaultBodyLimit::max(16384))
            .with_state(app)
    }
    fn process(&self, request: Request) -> Result<Value> {
        use Request::*;
        let id = match &request {
            List { resource }
            | Preview { resource, .. }
            | Test { resource, .. }
            | Cancel { resource, .. }
            | Activate { resource, .. }
            | Revoke { resource, .. } => resource,
        };
        ensure!(identifier(id), "unknown resource");
        let bytes = fs::read(self.registry.join(format!("{id}.json")))?;
        let registry: Value = serde_json::from_slice(&bytes)?;
        let entries = registry["rest"]
            .as_object()
            .context("missing connections")?;
        let key = match &request {
            List { .. } => {
                let mut connections = Vec::new();
                for (name, entry) in entries {
                    ensure!(identifier(name), "invalid connection");
                    let key = Key {
                        resource: id.clone(),
                        name: name.clone(),
                        revision: entry["revision"].as_str().context("revision")?.to_owned(),
                    };
                    let domain = self.permissions.domain(&key)?;
                    let spec = &entry["spec"];
                    let mut row = json!({"name":name,"resource":id,"schema":entry["schema"],
                        "revision":key.revision,"spec":spec,"active":domain.is_some(),
                        "domain":domain.as_deref().or_else(||entry["prefill"]["domain"].as_str()).unwrap_or_default()});
                    if let Some(param) = spec["auth"]["parameter"].as_str() {
                        row["secretLabel"] = json!(spec["parameters"][param]["label"]
                            .as_str()
                            .filter(|s| !s.is_empty())
                            .unwrap_or("API credential"));
                    }
                    connections.push(row);
                }
                return Ok(json!({"connections":connections}));
            }
            Preview { name, revision, .. }
            | Test { name, revision, .. }
            | Cancel { name, revision, .. }
            | Activate { name, revision, .. }
            | Revoke { name, revision, .. } => {
                ensure!(
                    identifier(name)
                        && entries
                            .get(name)
                            .is_some_and(|b| b["revision"] == *revision),
                    "stale or unknown connection"
                );
                Key {
                    resource: id.clone(),
                    name: name.clone(),
                    revision: revision.clone(),
                }
            }
        };
        let binding = &entries[&key.name];
        let lock = || {
            self.sessions
                .lock()
                .map_err(|_| anyhow::anyhow!("setup unavailable"))
        };
        match request {
            List { .. } => unreachable!(),
            Preview { domain, secret, .. } => {
                let mut s = lock()?;
                ensure!(
                    self.permissions.domain(&key)?.is_none(),
                    "revoke before changing settings"
                );
                s.preview(&key, binding, &domain, &secret)
            }
            Test { ticket, .. } => {
                let entry = lock()?.take(&ticket, &key, false)?;
                let review =
                    crate::review::Review::new(&binding["spec"], &entry.domain, &entry.secret)?;
                let response = review.exchange()?;
                lock()?.complete(entry, response)
            }
            Cancel { ticket, .. } => {
                let mut s = lock()?;
                if s.tickets
                    .get(&ticket)
                    .is_some_and(|(entry, _)| entry.key == key)
                {
                    s.tickets.remove(&ticket);
                }
                Ok(json!({}))
            }
            Activate { ticket, .. } => {
                let mut s = lock()?;
                let entry = s.take(&ticket, &key, true)?;
                ensure!(self.permissions.domain(&key)?.is_none(), "already active");
                self.permissions.grant(&entry)?;
                s.cancel(&key);
                Ok(json!({"active":true}))
            }
            Revoke { .. } => {
                let mut s = lock()?;
                s.cancel(&key);
                self.permissions.revoke(&key)?;
                Ok(json!({"active":false}))
            }
        }
    }
}

async fn dispatch(
    State(app): State<Arc<Backend>>,
    headers: HeaderMap,
    body: axum::body::Bytes,
) -> Result<impl axum::response::IntoResponse, StatusCode> {
    if !allowed(&headers) {
        return Err(StatusCode::FORBIDDEN);
    }
    let request = serde_json::from_slice(&body).map_err(|_| StatusCode::BAD_REQUEST)?;
    let lease = app
        .slots
        .clone()
        .try_acquire_owned()
        .map_err(|_| StatusCode::TOO_MANY_REQUESTS)?;
    let reply = tokio::task::spawn_blocking(move || {
        let _lease = lease;
        app.process(request)
    })
    .await
    .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
    .map_err(|_| StatusCode::BAD_REQUEST)?;
    Ok(([("cache-control", "no-store")], Json(reply)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderMap;
    #[test]
    fn grants_survive_restart_but_not_revocation_or_connector_changes() -> Result<()> {
        use crate::{rest_config::RestConfig, Plan};
        use std::os::unix::fs::PermissionsExt;
        let root = std::env::temp_dir().join(random_id()?);
        let dir = root.join("news");
        fs::create_dir_all(&dir)?;
        let entry = Pending::new(
            "news",
            "one",
            "v1",
            "actual.example.org",
            "private-test-token",
        );
        let store = Files(root.clone());
        let registry = root.join("registry.json");
        fs::write(
            &registry,
            json!({"rest":{"one":{"schema":"hn","revision":"v1",
            "prefill":{"domain":"other.example.org"},
            "spec":{"tables":{"stories":{"columns":{"id":"VARCHAR"},"list":{"path":"/news"}}}}}}})
            .to_string(),
        )?;
        let snapshot = || -> Result<RestConfig> {
            let mut cfg = RestConfig {
                manifest: registry.clone(),
                secret: Some(dir.clone()),
                ..Default::default()
            };
            cfg.snapshot()?;
            Ok(cfg)
        };
        let empty = snapshot()?;
        assert!(Plan::load("hn.stories", empty.clone())?.offline);
        store.grant(&entry)?;
        assert_eq!(
            fs::metadata(dir.join("one.json"))?.permissions().mode() & 0o777,
            0o600
        );
        assert!(Plan::load("hn.stories", empty)?.offline);
        let reopened = Files(root.clone());
        assert_eq!(
            reopened.domain(&entry.key)?.as_deref(),
            Some("actual.example.org")
        );
        let mut changed = entry.key.clone();
        changed.revision = "v2".into();
        assert_eq!(reopened.domain(&changed)?, None);
        let active = snapshot()?;
        assert!(!serde_json::to_string(&active)?.contains("private-test-token"));
        let plan = Plan::load("hn.stories", active.clone())?;
        assert!(!plan.offline);
        assert_eq!(plan.base, "https://actual.example.org");
        reopened.revoke(&entry.key)?;
        assert!(Plan::load("hn.stories", active.clone()).is_err());
        assert!(Plan::load("hn.stories", snapshot()?)?.offline);
        assert_eq!(fs::read_dir(&dir)?.count(), 0);
        store.grant(&entry)?;
        assert!(active != snapshot()?);
        fs::remove_dir_all(root)?;
        Ok(())
    }

    #[derive(Default)]
    struct MockPermissions(std::sync::Mutex<HashMap<Key, String>>);
    impl Permissions for MockPermissions {
        fn domain(&self, key: &Key) -> Result<Option<String>> {
            Ok(self.0.lock().unwrap().get(key).cloned())
        }
        fn grant(&self, entry: &Pending) -> Result<()> {
            self.0
                .lock()
                .unwrap()
                .insert(entry.key.clone(), entry.domain.clone());
            Ok(())
        }
        fn revoke(&self, key: &Key) -> Result<()> {
            self.0.lock().unwrap().remove(key);
            Ok(())
        }
    }

    #[test]
    fn host_backend_previews_without_network_and_keeps_keys_private() -> Result<()> {
        use serde_json::json;
        let dir = std::env::temp_dir().join(random_id()?);
        fs::create_dir(&dir)?;
        let config = json!({"rest":{"north":{"schema":"orders","revision":"r1",
            "prefill":{"domain":"suggested.example.org"},
            "spec":{"parameters":{"key":{"type":"secret","required":true,"label":"API key"}},
                "auth":{"type":"bearer","parameter":"key"},
                "check":{"table":"orders","operation":"list"},
                "tables":{"orders":{"columns":{"id":"BIGINT"},"list":{"path":"/orders"}}}}}}});
        fs::write(dir.join("sales.json"), config.to_string())?;
        let app = Backend::new(dir.clone(), MockPermissions::default());
        let send = |data| app.process(serde_json::from_value(data)?);
        let list = || send(json!({"resource":"sales","action":"list"}));
        assert_eq!(list()?["connections"][0]["active"], false);
        let payload = json!({"resource":"sales","name":"north","revision":"r1","action":"preview",
            "domain":"actual.example.org","secret":"never-print"});
        let preview = send(payload.clone())?;
        assert!(!preview.to_string().contains("never-print"));
        assert!(preview["request"]
            .as_str()
            .unwrap()
            .contains("actual.example.org"));
        send(
            json!({"resource":"sales","name":"north","revision":"r1","action":"cancel","ticket":preview["ticket"]}),
        )?;
        assert!(app.sessions.lock().unwrap().tickets.is_empty());
        let mut activate = json!({"resource":"sales","name":"north","revision":"r1","action":"activate",
            "ticket":preview["ticket"]});
        assert!(send(activate.clone()).is_err());
        assert_eq!(list()?["connections"][0]["active"], false);
        let again = send(payload)?;
        let key = Key {
            resource: "sales".into(),
            name: "north".into(),
            revision: "r1".into(),
        };
        // Exercise completion independently of the real one-request HTTP tests.
        let mut s = app.sessions.lock().unwrap();
        let entry = s.take(again["ticket"].as_str().unwrap(), &key, false)?;
        activate["ticket"] = s.complete(entry, json!({"ok":true}))?["ticket"].clone();
        drop(s);
        assert!(send(activate.clone()).is_ok());
        assert!(send(activate).is_err());
        let status = list()?;
        assert_eq!(status["connections"][0]["domain"], "actual.example.org");
        assert!(!status.to_string().contains("never-print"));
        assert!(send(json!({"resource":"../sales","action":"list"})).is_err());
        send(json!({"resource":"sales","name":"north","revision":"r1","action":"revoke"}))?;
        assert_eq!(list()?["connections"][0]["active"], false);
        fs::remove_dir_all(dir)?;
        Ok(())
    }

    #[test]
    fn setup_accepts_json_independently_of_the_public_address() {
        let mut h = HeaderMap::new();
        h.insert("content-type", "application/json".parse().unwrap());
        assert!(allowed(&h));
        h.insert("host", "tunnel.internal:8080".parse().unwrap());
        h.insert("origin", "https://portal.example".parse().unwrap());
        h.insert("sec-fetch-site", "same-origin".parse().unwrap());
        assert!(allowed(&h));
    }

    #[test]
    fn setup_rejects_non_json_and_untrusted_fetch_contexts() {
        let mut h = HeaderMap::new();
        assert!(!allowed(&h));
        for content in [
            "text/plain",
            "application/x-www-form-urlencoded",
            "multipart/form-data",
        ] {
            h.insert("content-type", content.parse().unwrap());
            assert!(!allowed(&h));
        }
        h.insert("content-type", "application/json".parse().unwrap());
        for site in ["cross-site", "same-site", "none", "invalid", ""] {
            h.insert("sec-fetch-site", site.parse().unwrap());
            assert!(!allowed(&h));
        }
    }

    #[test]
    fn checks_and_approval_are_distinct_operations() {
        let binding = serde_json::json!({"revision":"r1","schema":"hn",
            "prefill":{"domain":"hn.algolia.com"},
            "spec":{"check":{"operation":"list","table":"news"},
                "tables":{"news":{"columns":{"id":"VARCHAR"},"list":{"path":"/news"}}}}});
        let key = Key {
            resource: "news".into(),
            name: "one".into(),
            revision: "r1".into(),
        };
        let mut state = Sessions::default();
        let start = state
            .preview(&key, &binding, "public.example.org", "")
            .unwrap();
        assert!(start["request"]
            .as_str()
            .unwrap()
            .contains("public.example.org"));
        let id = start["ticket"].as_str().unwrap();
        let pending = state.take(id, &key, false).unwrap();
        let failed = state
            .complete(pending, serde_json::json!({"ok":false}))
            .unwrap();
        assert!(failed.get("ticket").is_none());
        assert!(state.take(id, &key, true).is_err());
        let start = state
            .preview(&key, &binding, "public.example.org", "")
            .unwrap();
        let pending = state
            .take(start["ticket"].as_str().unwrap(), &key, false)
            .unwrap();
        let result = state
            .complete(pending, serde_json::json!({"ok":true}))
            .unwrap();
        let id = result["ticket"].as_str().unwrap();
        let activated = state.take(id, &key, true).unwrap();
        assert_eq!(activated.domain, "public.example.org");
        assert!(state.take(id, &key, true).is_err());
        let mut stale = key;
        stale.revision = "old".into();
        assert!(state
            .preview(&stale, &binding, "public.example.org", "")
            .is_err());
    }
    #[test]
    fn one_shot_and_revision_binding() {
        let mut sessions = Sessions::default();
        let pending = Pending::new("resource", "north", "v1", "api.example.org", "hidden");
        let preview = sessions.issue(pending.clone(), false).unwrap();
        assert!(sessions.take(&preview, &pending.key, true).is_err());
        let preview = sessions.issue(pending.clone(), false).unwrap();
        let consumed = sessions.take(&preview, &pending.key, false).unwrap();
        assert!(sessions.take(&preview, &pending.key, false).is_err());
        let ok = sessions.issue(consumed, true).unwrap();
        let mut changed = pending.key.clone();
        changed.revision = "v2".into();
        assert!(sessions.take(&ok, &changed, true).is_err());
        let id = sessions.issue(pending.clone(), false).unwrap();
        let checked = sessions.take(&id, &pending.key, false).unwrap();
        let ok = sessions.issue(checked, true).unwrap();
        let mut other = pending.key.clone();
        other.name = "south".into();
        assert!(sessions.take(&ok, &other, true).is_err());
        let id = sessions.issue(pending.clone(), false).unwrap();
        let checked = sessions.take(&id, &pending.key, false).unwrap();
        let ok = sessions.issue(checked, true).unwrap();
        sessions.cancel(&pending.key);
        assert!(sessions.take(&ok, &pending.key, true).is_err());
    }
}
