use serde_json::{json, Value};
use std::{
    env, fs,
    io::{Read, Write},
    net::TcpListener,
    process::Command,
    thread,
};

fn fixture(resource: &std::path::Path) -> String {
    let spec: Value =
        serde_json::from_slice(&fs::read(resource.join("rest/algolia.json")).unwrap()).unwrap();
    assert!(spec.get("base_url").is_none());
    json!({"base_url":"https://hn.algolia.com","tables":spec["tables"]}).to_string()
}

#[test]
fn live_front_page_reads_current_records_on_every_scan() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let resource = root.join("../../examples/ui-vega/.datapath/resources/hacker_news");
    let source = fixture(&resource);
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let manifest = root.join(format!("target/news-{}.yaml", std::process::id()));
    fs::write(
        &manifest,
        source.replace(
            "https://hn.algolia.com",
            &format!("http://{}", listener.local_addr().unwrap()),
        ),
    )
    .unwrap();
    let server = thread::spawn(move || {
        for id in ["7", "8"] {
            let (mut client, _) = listener.accept().unwrap();
            let mut buf = [0; 4096];
            let n = client.read(&mut buf).unwrap();
            assert!(String::from_utf8_lossy(&buf[..n])
                .starts_with("GET /api/v1/search?tags=front_page&hitsPerPage=100 HTTP/"));
            let body=json!({"hits":[{"objectID":id,"title":"Test","points":0,"author":"ann","url":null,"created_at":"2026-03-05T00:00:00Z"}]}).to_string();
            write!(client,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
        }
    });
    let ext = env::current_exe()
        .unwrap()
        .ancestors()
        .nth(3)
        .unwrap()
        .join("rest.duckdb_extension");
    for id in ["7", "8"] {
        let result = Command::new(env::var("DUCKDB").unwrap_or_else(|_| "duckdb".into()))
            .env("REST_MANIFEST", &manifest)
            .args([
                "-unsigned",
                "-no-agent",
                "-init",
                "/dev/null",
                "-json",
                "-c",
            ])
            .arg(format!(
                "LOAD '{}'; FROM rest_scan('front_page');",
                ext.display()
            ))
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        assert_eq!(
            serde_json::from_slice::<Value>(&result.stdout).unwrap(),
            json!([{"id":id,"title":"Test","author":"ann","points":0,"url":null,"created_at":"2026-03-05T00:00:00Z"}])
        );
    }
    server.join().unwrap();
    fs::remove_file(manifest).unwrap();
}

#[test]
fn ndc_reads_projected_columns_and_honors_limits() {
    let dir = env::current_exe().unwrap();
    let binary = dir.ancestors().nth(2).unwrap().join("query");
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let file = root.join("../../examples/ui-vega/.datapath/resources/hacker_news");
    let manifest = root.join(format!("target/ndc-{}.yaml", std::process::id()));
    fs::write(
        &manifest,
        fixture(&file).replace(
            "https://hn.algolia.com",
            &format!("http://{}", listener.local_addr().unwrap()),
        ),
    )
    .unwrap();
    let request = |body: Value| {
        let mut child = Command::new(&binary)
            .env("REST_MANIFEST", &manifest)
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .spawn()
            .expect("Rust NDC query adapter");
        write!(child.stdin.take().unwrap(), "{body}").unwrap();
        child.wait_with_output().unwrap()
    };
    let mut body = json!({"collection":"front_page","arguments":{},"collection_relationships":{},
        "query":{"fields":{"article":{"type":"column","column":"title"},"points":{"type":"column","column":"points"}},"limit":0}});
    let smoke = request(body.clone());
    assert!(
        smoke.status.success(),
        "{}",
        String::from_utf8_lossy(&smoke.stderr)
    );
    assert_eq!(
        serde_json::from_slice::<Value>(&smoke.stdout).unwrap(),
        json!([{"rows":[]}])
    );
    body["query"]["limit"] = json!(1);
    let mut invalid = body.clone();
    invalid["collection"] = json!("front_page'); SELECT 1;--");
    assert!(!request(invalid).status.success());
    let mut invalid = body.clone();
    invalid["query"]["predicate"] = json!({"type":"and","expressions":[{}]});
    assert!(!request(invalid).status.success());
    body["query"]["offset"] = json!(1);
    let server = thread::spawn(move || {
        let (mut client, _) = listener.accept().unwrap();
        let mut buf = [0; 4096];
        let _ = client.read(&mut buf).unwrap();
        let data = json!({"hits":[{"title":"Skip"},{"title":"Read","points":0},{"title":"Skip"}]})
            .to_string();
        write!(client,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",data.len(),data).unwrap();
    });
    let result = request(body);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        serde_json::from_slice::<Value>(&result.stdout).unwrap(),
        json!([{"rows":[{"article":"Read","points":0}]}])
    );
    server.join().unwrap();
    fs::remove_file(manifest).unwrap();
}

#[test]
fn http_driver_reads_a_file_without_modifying_it() {
    let binary = env!("CARGO_BIN_EXE_query");
    let temp = env::temp_dir().join(format!("ndc-file-{}", std::process::id()));
    fs::create_dir(&temp).unwrap();
    let db = temp.join("sample.duckdb");
    let result = Command::new(env::var("DUCKDB").unwrap())
        .arg(&db)
        .args([
            "-init",
            "/dev/null",
            "-c",
            "create table huge as select repeat('a', 17000000) as title; create table items as select 'ok' as title, 123 as private;",
        ])
        .status()
        .unwrap();
    assert!(result.success());
    let before = fs::read(&db).unwrap();
    let spec = json!({"storage":{"driver":"duckdb","path":"items.duckdb"},"schema":{"schema":{
       "collections":[{"name":"items","type":"item"},{"name":"huge","type":"item"}],"object_types":{"item":{"fields":{"title":{}}}}
    },"capabilities":{"version":"0.2.4"}}});
    fs::write(temp.join("sample.json"), spec.to_string()).unwrap();
    let mut server = Command::new(binary)
        .arg("serve")
        .env("DUCKDB", temp.join("no-cli"))
        .env("DUCKDB_REGISTRY", &temp)
        .env("DUCKDB_FILES", &temp)
        .env("BIND", "127.0.0.1:0")
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    use std::io::BufRead;
    let addr = std::io::BufReader::new(server.stdout.take().unwrap())
        .lines()
        .next()
        .expect("NDC listen address")
        .unwrap();
    struct Stop(std::process::Child);
    impl Drop for Stop {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
    let _stop = Stop(server);
    let send = |name: &str, col: &str| {
        reqwest::blocking::Client::new().post(format!("http://{addr}/ndc/sample/query"))
        .header("content-type","application/json")
        .body(json!({"collection":name,"query":{"fields":{"alias":{"type":"column","column":col}}}}).to_string()).send().unwrap()
    };
    let response = send("items", "title");
    assert_eq!(response.status(), 200);
    assert_eq!(
        serde_json::from_str::<Value>(&response.text().unwrap()).unwrap(),
        json!([{"rows":[{"alias":"ok"}]}])
    );
    assert_eq!(send("items", "private").status(), 400);
    assert_eq!(send("other", "title").status(), 400);
    assert_eq!(send("huge", "title").status(), 400);
    assert_eq!(send("items", "title").status(), 200);
    assert_eq!(before, fs::read(db).unwrap());
    fs::remove_dir_all(temp).unwrap();
}
