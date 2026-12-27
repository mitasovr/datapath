//! Build a preview without I/O. Only an explicit one-shot action calls exchange().
use super::*;
use reqwest::header::{HeaderName, HeaderValue};
use serde_json::json;
use std::{io::Read, time::Duration};

pub struct Review {
    plan: Plan,
    url: Url,
    header: Option<(HeaderName, HeaderValue)>,
    secret: String,
}

// Conservative allow-list of public unicast space. Exclude special-purpose
// networks (IANA IPv4/IPv6 special registries), including mapped and transition addresses.
fn public_address(ip: std::net::IpAddr) -> bool {
    match ip {
        std::net::IpAddr::V4(v) => !matches!(
            v.octets(),
            [0 | 10 | 127 | 224..=255, ..]
                | [100, 64..=127, ..]
                | [169, 254, ..]
                | [172, 16..=31, ..]
                | [192, 0, 0 | 2, _]
                | [192, 88, 99, _]
                | [192, 168, ..]
                | [198, 18 | 19, ..]
                | [198, 51, 100, _]
                | [203, 0, 113, _]
        ),
        std::net::IpAddr::V6(v) => {
            let [a, b, ..] = v.segments();
            (0x2000..=0x3fff).contains(&a)
                && !matches!(
                    (a, b),
                    (0x2001, 0..=0x1ff | 0xdb8) | (0x2002, _) | (0x3fff, 0..=0xfff)
                )
        }
    }
}

pub(crate) fn pinned(
    builder: reqwest::blocking::ClientBuilder,
    url: &Url,
) -> Result<reqwest::blocking::ClientBuilder> {
    use std::net::ToSocketAddrs;
    #[cfg(test)]
    if url.host_str() == Some("127.0.0.1") && url.scheme() == "http" {
        return Ok(builder);
    }
    let host = url.domain().context("expected DNS host")?;
    ensure!(
        url.origin().ascii_serialization() == target(host)?
            && url.username().is_empty()
            && url.password().is_none(),
        "unexpected origin"
    );
    // Resolve the fully qualified name once. Never let a proxy or second
    // resolution change the approved peer between validation and TLS.
    let peers: Vec<_> = (format!("{host}."), 443).to_socket_addrs()?.collect();
    ensure!(
        !peers.is_empty() && peers.iter().all(|p| public_address(p.ip())),
        "non-public address"
    );
    Ok(builder
        .no_proxy()
        .https_only(true)
        .resolve_to_addrs(host, &peers))
}

pub(crate) fn target(domain: &str) -> Result<String> {
    ensure!(
        domain.len() <= 253
            && domain.split('.').all(|label| !label.is_empty()
                && label.len() <= 63
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')),
        "expected a hostname"
    );
    let domain = domain.to_ascii_lowercase();
    ensure!(
        domain.contains('.')
            && ![".localhost", ".internal", ".local", ".home.arpa", ".onion"]
                .iter()
                .any(|suffix| domain.ends_with(suffix)),
        "public domain required"
    );
    let origin = format!("https://{domain}");
    let url = Url::parse(&origin)?;
    ensure!(
        url.origin().ascii_serialization() == origin && url.domain().is_some(),
        "invalid host"
    );
    Ok(origin)
}

pub(crate) fn manifest(spec: &Value, origin: &str) -> Result<Manifest> {
    let mut spec = spec.clone();
    let obj = spec.as_object_mut().context("REST definition")?;
    ensure!(
        !obj.contains_key("base_url") && !obj.contains_key("domain"),
        "reserved address"
    );
    obj.remove("check");
    obj.remove("parameters");
    if let Some(auth) = obj.get_mut("auth").and_then(Value::as_object_mut) {
        auth.remove("parameter");
    }
    obj.insert("base_url".into(), json!(origin));
    let manifest: Manifest = serde_json::from_value(spec)?;
    for table in manifest.tables.values() {
        for (path, detail) in std::iter::once((&table.list.path, false))
            .chain(table.get.iter().map(|g| (&g.path, true)))
        {
            let path = if detail {
                path.replace("{id}", "1")
            } else {
                path.clone()
            };
            ensure!(
                path.starts_with('/')
                    && !path.starts_with("//")
                    && !path.contains(['\\', '#', '{', '}', '$'])
                    && !path.chars().any(|c| c.is_control() || c.is_whitespace()),
                "invalid path"
            );
            let url = Url::parse(&format!("{origin}{path}"))?;
            ensure!(
                url.origin().ascii_serialization() == origin
                    && url.path() == path.split('?').next().unwrap(),
                "invalid path"
            );
        }
    }
    Ok(manifest)
}

impl Review {
    pub fn new(spec: &Value, domain: &str, secret: &str) -> Result<Self> {
        let origin = target(domain)?;
        let check = &spec["check"];
        ensure!(check["operation"] == "list", "unsupported check");
        let name = check["table"].as_str().context("check table")?;
        let source = manifest(spec, &origin)?;
        let header = if let Some(auth) = &source.auth {
            ensure!(
                secret == secret.trim() && !secret.is_empty() && secret.len() <= 4096,
                "missing credential"
            );
            let text = match auth {
                http::Auth::Bearer => format!("Bearer {secret}"),
                _ => secret.to_owned(),
            };
            let mut value = HeaderValue::from_str(&text).context("invalid credential")?;
            value.set_sensitive(true);
            Some((auth.header()?, value))
        } else {
            ensure!(secret.is_empty(), "unexpected secret");
            None
        };
        let mut plan = Plan::from_manifest(name, source, RestConfig::default())?;
        // Never load a persisted key for the test. The supplied key belongs to this review.
        plan.policy = http::Policy::new(0, None, None, RestConfig::default())?;
        let url = Scan::new(&plan, &[])?.page_url()?;
        Ok(Self {
            plan,
            url,
            header,
            secret: secret.to_owned(),
        })
    }

    pub fn preview(&self) -> String {
        let auth = self
            .header
            .as_ref()
            .map(|(name, _)| format!("\n{name}: [redacted]"))
            .unwrap_or_default();
        format!(
            "GET {} HTTP/1.1\nHost: {}\nUser-Agent: datapath-rest/0.1\nAccept: */*{auth}",
            &self.url.as_str()[self.url.origin().ascii_serialization().len()..],
            self.url.host_str().unwrap_or_default()
        )
    }

    fn accepts(&self, status: u16, body: &[u8]) -> bool {
        if status != 200 {
            return false;
        }
        let Ok(mut scan) = Scan::new(&self.plan, &[]) else {
            return false;
        };
        scan.client.protect(&self.secret);
        if scan
            .consume(reqwest::StatusCode::OK, body.to_vec())
            .is_err()
        {
            return false;
        }
        // Validate every row of this page, including a malformed final record.
        scan.done = true;
        while !scan.rows.as_slice().is_empty() {
            if scan.next(512).is_err() {
                return false;
            }
        }
        true
    }

    pub fn exchange(&self) -> Result<Value> {
        let client = pinned(reqwest::blocking::Client::builder(), &self.url)?
            .http1_only()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .timeout(Duration::from_secs(15))
            .user_agent("datapath-rest/0.1")
            .build()?;
        let mut request = client.get(self.url.clone());
        if let Some((name, value)) = &self.header {
            request = request.header(name, value.clone());
        }
        let response = request
            .send()
            .map_err(|_| anyhow::anyhow!("connection failed"))?;
        let status = response.status();
        let mut text = format!("{:?} {status}\n", response.version());
        for (k, v) in response.headers() {
            let value = match k.as_str() {
                "set-cookie" | "authorization" | "proxy-authorization" | "location" => "[redacted]",
                _ if self.header.as_ref().is_some_and(|(name, _)| k == name) => "[redacted]",
                _ => v.to_str().unwrap_or("[binary]"),
            };
            text.push_str(&format!("{k}: {value}\n"));
        }
        let mut body = Vec::new();
        response.take(MAX_BYTES + 1).read_to_end(&mut body)?;
        ensure!(body.len() as u64 <= MAX_BYTES, "response too large");
        text.push('\n');
        let raw = String::from_utf8_lossy(&body);
        if !self.secret.is_empty() && raw.contains('\\') {
            // Escaped JSON characters can disguise a reflected credential.
            if let Ok(value) = serde_json::from_slice::<Value>(&body) {
                text.push_str(&serde_json::to_string(&value)?);
            } else {
                text.push_str(&raw);
            }
        } else {
            text.push_str(&raw);
        }
        if !self.secret.is_empty() {
            text = text.replace(&self.secret, "[redacted]");
            let mut query = Url::parse("https://redacted.invalid")?;
            query.query_pairs_mut().append_pair("v", &self.secret);
            if let Some(encoded) = query.query().and_then(|v| v.strip_prefix("v=")) {
                text = text.replace(encoded, "[redacted]");
            }
            let escaped = serde_json::to_string(&self.secret)?;
            text = text.replace(&escaped[1..escaped.len() - 1], "[redacted]");
        }
        Ok(
            json!({"ok":self.accepts(status.as_u16(),&body),"request":self.preview(),"response":text}),
        )
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn spec() -> Value {
        json!({"check":{"table":"orders","operation":"list"},
         "parameters":{"key":{"type":"secret","required":true}},
         "auth":{"type":"api_key","header":"X-API-Key","parameter":"key"},
         "tables":{"orders":{"columns":{"id":"BIGINT"},"list":{"path":"/orders","records":"items",
            "pagination":{"type":"page","parameter":"page","size_parameter":"limit","size":10,"start":1}}}}})
    }

    #[test]
    fn preview_without_io_and_validate_full_page() {
        let request = Review::new(&spec(), "api.example.org", "private-123").unwrap();
        let preview = request.preview();
        assert!(preview.contains("/orders?page=1&limit=10"));
        assert!(preview.contains("api.example.org"));
        assert!(!preview.contains("private-123"));
        assert!(request.accepts(200, br#"{"items":[{"id":1}]}"#));
        assert!(!request.accepts(200, br#"{"items":[{"id":1},{"id":"bad"}]}"#));
        assert!(!request.accepts(200, br#"{"records":[]}"#));
        assert!(!request.accepts(401, br#"{"items":[]}"#));
        assert!(!request.accepts(302, br#"{"items":[]}"#));
    }

    #[test]
    fn reflected_credentials_block_review_and_live_rows() {
        let request = Review::new(&spec(), "api.example.org", "private-123").unwrap();
        for body in [
            br#"{"items":[{"id":1,"echo":"private-123"}]}"#.as_slice(),
            br#"{"items":[],"next":"private\u002d123"}"#.as_slice(),
        ] {
            assert!(!request.accepts(200, body));
            let mut scan = Scan::new(&request.plan, &[]).unwrap();
            scan.client.protect("private-123");
            assert!(scan
                .consume(reqwest::StatusCode::OK, body.to_vec())
                .is_err());
        }
    }

    #[test]
    fn rejects_non_public_targets() {
        for name in [
            "localhost",
            "db",
            "127.0.0.1",
            "2130706433",
            "x.example:8443",
            "service.localhost",
            "host.docker.internal",
        ] {
            assert!(target(name).is_err(), "{name}");
        }
        for address in [
            "0.0.0.0",
            "127.0.0.1",
            "169.254.169.254",
            "10.0.0.1",
            "172.31.0.1",
            "192.168.0.1",
            "100.64.0.1",
            "192.0.2.1",
            "198.18.0.1",
            "224.0.0.1",
            "::1",
            "fc00::1",
            "fe80::1",
            "::ffff:10.0.0.1",
            "2001:db8::1",
            "2002:7f00:1::",
            "64:ff9b::a00:1",
        ] {
            assert!(!public_address(address.parse().unwrap()), "{address}");
        }
        for address in ["1.1.1.1", "2606:4700:4700::1111"] {
            assert!(public_address(address.parse().unwrap()));
        }
    }

    #[test]
    fn rejects_override_and_incomplete_parameters() {
        for host in [
            "",
            "http://host",
            "example.com/path",
            "example.com?fake",
            "a@b.com",
            "x.org\\foo",
            "a.org#fragment",
        ] {
            assert!(Review::new(&spec(), host, "value").is_err(), "{host}");
        }
        assert!(Review::new(&spec(), "api.example.org", "").is_err());
        assert!(Review::new(&spec(), "api.example.org", " padded ").is_err());
        let mut bad = spec();
        bad["auth"]["header"] = json!("Accept");
        assert!(Review::new(&bad, "api.example.org", "abc").is_err());
        for path in [
            "//evil.org",
            "/\\evil.org",
            "https://evil.org/",
            "/foo#bar",
            "/{url}",
        ] {
            let mut s = spec();
            s["tables"]["orders"]["list"]["path"] = json!(path);
            assert!(Review::new(&s, "api.example.org", "key").is_err(), "{path}");
        }
    }

    #[test]
    fn one_exchange_even_on_redirect_or_rate_limit() {
        use std::{
            io::{Read, Write},
            net::TcpListener,
        };
        for status in [200, 302, 429] {
            let socket = TcpListener::bind("127.0.0.1:0").unwrap();
            let url = format!("http://{}", socket.local_addr().unwrap());
            let mut review = Review::new(&spec(), "api.example.org", "private-123").unwrap();
            review.url = Url::parse(&format!("{url}/orders")).unwrap();
            let task = std::thread::spawn(move || {
                let (mut client, _) = socket.accept().unwrap();
                let mut buf = [0; 4096];
                let n = client.read(&mut buf).unwrap();
                assert!(String::from_utf8_lossy(&buf[..n]).contains("private-123"));
                let body = r#"{"items":[],"echo":"private\u002d123"}"#;
                write!(client,"HTTP/1.1 {status} Test\r\nLocation: {url}/other\r\nSecret-Echo: private-123\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len()).unwrap();
            });
            let result = review.exchange().unwrap();
            task.join().unwrap();
            assert_eq!(result["ok"], false); // Reflected credential, even on HTTP 200.
            assert!(!result.to_string().contains("private"));
            assert!(result["response"]
                .as_str()
                .unwrap()
                .contains(&status.to_string()));
        }
    }
}
