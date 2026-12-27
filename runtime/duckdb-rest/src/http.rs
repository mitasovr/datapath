//! One immutable URL per page. Retries consume the same pacing budget.
use anyhow::{ensure, Context, Result};
use reqwest::{
    blocking::Client,
    header::{HeaderMap, HeaderName, HeaderValue, AUTHORIZATION, RETRY_AFTER},
    redirect::Policy as Redirect,
    StatusCode, Url,
};
use std::time::{Duration, Instant, SystemTime};

use serde::Deserialize;
use std::io::Read;

#[derive(Clone, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum Auth {
    Bearer,
    ApiKey { header: String },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Credential {
    origin: String,
    token: String,
}

impl Auth {
    pub(super) fn header(&self) -> Result<HeaderName> {
        match self {
            Self::Bearer => Ok(AUTHORIZATION),
            Self::ApiKey { header } => {
                let name =
                    HeaderName::from_bytes(header.as_bytes()).context("invalid API key header")?;
                ensure!(
                    !matches!(
                        name.as_str(),
                        "accept"
                            | "user-agent"
                            | "host"
                            | "connection"
                            | "transfer-encoding"
                            | "content-length"
                            | "te"
                            | "upgrade"
                            | "trailer"
                            | "cookie"
                            | "forwarded"
                            | "expect"
                            | "origin"
                            | "referer"
                            | "accept-encoding"
                            | "keep-alive"
                    ) && !name.as_str().starts_with("proxy-")
                        && !name.as_str().starts_with("x-forwarded-"),
                    "reserved API key header"
                );
                Ok(name)
            }
        }
    }

    fn headers(&self, url: &Url, config: &super::RestConfig) -> Result<HeaderMap> {
        let path = config.secret.as_deref().context("missing credential")?;
        let raw = std::fs::read(path).context("missing credential file")?;
        super::check_version(config.credential.as_deref(), &raw, "credential")?;
        let credential: Credential = if config.mounted {
            let grant: super::rest_config::Grant =
                serde_json::from_slice(&raw).map_err(|_| anyhow::anyhow!("invalid approval"))?;
            Credential {
                origin: grant.origin,
                token: grant.token,
            }
        } else {
            serde_json::from_slice(&raw).map_err(|_| anyhow::anyhow!("invalid credential"))?
        };
        let local = matches!(url.host_str(), Some("127.0.0.1" | "[::1]"));
        ensure!(
            url.origin().ascii_serialization() == credential.origin
                && (url.scheme() == "https" || local),
            "invalid credential origin"
        );
        let token = credential.token;
        ensure!(!token.trim().is_empty(), "empty credential");
        let value = match self {
            Self::Bearer => format!("Bearer {token}"),
            Self::ApiKey { .. } => token,
        };
        let mut value = HeaderValue::from_str(&value).context("invalid credential")?;
        value.set_sensitive(true);
        let mut headers = HeaderMap::new();
        headers.insert(self.header()?, value);
        Ok(headers)
    }
}

#[derive(Clone)]
pub(super) struct Policy {
    config: super::RestConfig,
    auth: Option<Auth>,
    retries: u8,
    interval: Duration,
}

impl Policy {
    pub fn new(
        retries: u8,
        rate: Option<u32>,
        auth: Option<Auth>,
        config: super::RestConfig,
    ) -> Result<Self> {
        if let Some(a) = &auth {
            a.header()?;
        }
        ensure!(retries <= 5, "retries must be between 0 and 5");
        ensure!(rate != Some(0), "requests_per_second must be positive");
        Ok(Self {
            config,
            auth,
            retries,
            interval: rate.map_or(Duration::ZERO, |r| {
                Duration::from_nanos(1_000_000_000u64.div_ceil(r as u64))
            }),
        })
    }
}

pub(super) struct Requester {
    client: Client,
    protected: Vec<String>,
    origin: String,
    policy: Policy,
    next: Instant,
    deadline: Option<Instant>,
}

fn retry_after(value: &str) -> Option<Duration> {
    if let Ok(seconds) = value.trim().parse::<u64>() {
        return Some(Duration::from_secs(seconds));
    }
    httpdate::parse_http_date(value)
        .ok()
        .map(|t| t.duration_since(SystemTime::now()).unwrap_or_default())
}

impl Requester {
    pub(super) fn protect(&mut self, secret: &str) {
        if secret.is_empty() {
            return;
        }
        let mut url = Url::parse("https://redacted.invalid").unwrap();
        url.query_pairs_mut().append_pair("v", secret);
        self.protected.push(url.query().unwrap()[2..].to_owned());
        let escaped = serde_json::to_string(secret).unwrap();
        self.protected
            .push(escaped[1..escaped.len() - 1].to_owned());
    }

    pub(super) fn check_response(&self, body: &serde_json::Value) -> Result<()> {
        if !self.protected.is_empty() {
            // Normalize JSON escapes before checking all fields, including cursors.
            let text = serde_json::to_string(body)?;
            ensure!(
                !self.protected.iter().any(|key| text.contains(key)),
                "response reflects credential"
            );
        }
        Ok(())
    }

    pub fn new(policy: Policy, url: &Url) -> Result<Self> {
        let headers = policy
            .auth
            .as_ref()
            .map(|a| a.headers(url, &policy.config))
            .transpose()?
            .unwrap_or_default();
        let protected = if policy.config.mounted {
            match &policy.auth {
                None => None,
                Some(auth) => {
                    let value = headers[auth.header()?].to_str()?;
                    Some(
                        match auth {
                            Auth::Bearer => value
                                .strip_prefix("Bearer ")
                                .context("invalid authorization")?,
                            _ => value,
                        }
                        .to_owned(),
                    )
                }
            }
        } else {
            None
        };
        let builder = Client::builder().retry(reqwest::retry::never());
        let client = if policy.config.mounted {
            ensure!(
                policy.config.credential.is_some(),
                "REST connection requires approval"
            );
            super::review::pinned(builder, url)?
        } else {
            builder
        }
        .default_headers(headers)
        .redirect(Redirect::none())
        .timeout(Duration::from_secs(15))
        .user_agent("datapath-rest/0.1")
        .build()?;
        let mut requester = Self {
            protected: Vec::new(),
            client,
            origin: url.origin().ascii_serialization(),
            deadline: policy
                .config
                .version
                .as_ref()
                .map(|_| Instant::now() + Duration::from_secs(30)),
            policy,
            next: Instant::now(),
        };
        if let Some(key) = protected {
            requester.protect(&key)
        }
        Ok(requester)
    }

    pub fn get(&mut self, url: Url) -> Result<(StatusCode, Vec<u8>)> {
        let mut attempt = 0;
        loop {
            if let Some(end) = self.deadline {
                ensure!(self.next < end, "REST deadline");
            }
            std::thread::sleep(self.next.saturating_duration_since(Instant::now()));
            self.next = Instant::now() + self.policy.interval;
            ensure!(
                self.origin == url.origin().ascii_serialization(),
                "REST origin changed"
            );
            if self.policy.config.mounted {
                let cfg = &self.policy.config;
                let bytes = std::fs::read(cfg.secret.as_ref().context("missing approval")?)?;
                super::check_version(cfg.credential.as_deref(), &bytes, "REST approval")?;
            }
            let mut request = self.client.get(url.clone());
            if let Some(end) = self.deadline {
                let left = end
                    .checked_duration_since(Instant::now())
                    .context("REST deadline")?;
                request = request.timeout(left.min(Duration::from_secs(15)));
            }
            let mut response = request.send();
            let transient = match &mut response {
                Ok(r) if r.status() == StatusCode::OK => {
                    let mut bytes = Vec::new();
                    match r.take(super::MAX_BYTES + 1).read_to_end(&mut bytes) {
                        Ok(_) => return Ok((StatusCode::OK, bytes)),
                        Err(e) if attempt >= self.policy.retries => {
                            return Err(e).context("incomplete REST response")
                        }
                        Err(_) => true,
                    }
                }
                Ok(r) => matches!(r.status().as_u16(), 408 | 429 | 500 | 502 | 503 | 504),
                Err(e) => e.is_timeout() || e.is_connect(),
            };
            if !transient || attempt >= self.policy.retries {
                return response
                    .map(|r| (r.status(), Vec::new()))
                    .map_err(|e| e.without_url())
                    .context("REST request failed");
            }
            let delay = response
                .as_ref()
                .ok()
                .and_then(|r| r.headers().get(RETRY_AFTER))
                .and_then(|v| v.to_str().ok())
                .and_then(retry_after)
                .unwrap_or_else(|| Duration::from_millis(100 << attempt));
            ensure!(
                delay <= Duration::from_secs(5),
                "Retry-After exceeds wait budget"
            );
            self.next = self.next.max(Instant::now() + delay);
            attempt += 1;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_unapproved_destination_before_dns() {
        let config = super::super::RestConfig {
            mounted: true,
            ..Default::default()
        };
        let policy = Policy::new(0, None, None, config).unwrap();
        for url in [
            "http://127.0.0.1/",
            "https://127.0.0.1/",
            "https://localhost/",
            "https://example.org:8443/",
        ] {
            assert!(Requester::new(policy.clone(), &Url::parse(url).unwrap()).is_err());
        }
    }

    #[test]
    fn parses_retry_after() {
        assert_eq!(retry_after("2"), Some(Duration::from_secs(2)));
        assert_eq!(
            retry_after("Sun, 06 Nov 1994 08:49:37 GMT"),
            Some(Duration::ZERO)
        );
        assert_eq!(retry_after("bad"), None);
    }
}
