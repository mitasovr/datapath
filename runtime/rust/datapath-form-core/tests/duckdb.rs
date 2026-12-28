use datapath_form_core::{parse_registry, FormRuntime};
use serde_json::{json, Value};
use std::process::Command;

#[test]
#[ignore = "requires DUCKDB CLI from the REST SDK"]
fn journal_appends_are_atomic_and_reopenable() {
    let dir = tempfile::tempdir().unwrap();
    let folder = dir.path().join("project");
    std::fs::create_dir(&folder).unwrap();
    let db = folder.join("project.duckdb");
    let sql = |statement: &str| {
        let out = Command::new(std::env::var("DUCKDB").unwrap())
            .args(["-init", "/dev/null", "-no-agent", "-json"])
            .arg(&db)
            .args(["-c", statement])
            .output()
            .unwrap();
        assert!(
            out.status.success(),
            "{}",
            String::from_utf8_lossy(&out.stderr)
        );
        String::from_utf8(out.stdout).unwrap()
    };
    sql("create schema dp_notes; set schema=dp_notes; create sequence revision; create table edits(uuid varchar primary key, created_at varchar not null,
        event_order bigint default nextval('revision') not null, id varchar not null, value integer not null check(value>=0))");
    let spec = json!({"edit":{"type":"edit","resourceId":"notes","table":"edits",
        "storage":{"driver":"duckdb","path":"project.duckdb"},
        "schema":{"type":"object","additionalProperties":false,"required":["id","value"],
        "properties":{"id":{"type":"string"},"value":{"type":"integer"}}}}});
    std::fs::File::create(folder.join(".lock")).unwrap();
    let token = dir.path().join("token");
    std::fs::write(&token, "a".repeat(64)).unwrap();
    let service_spec = json!({"managed":true,"ownerSchema":"dp_notes","storage":spec["edit"]["storage"],"journals":{"edit":{"table":"edits","columns":["id","value"]}}});
    std::fs::write(dir.path().join("notes.json"), service_spec.to_string()).unwrap();
    struct Stop(std::process::Child);
    impl Drop for Stop {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
    let mut server = Stop(
        Command::new(std::env::var("DUCKDB_SERVICE_BIN").unwrap())
            .arg("serve")
            .env("BIND", "127.0.0.1:0")
            .env("DUCKDB_FILES", dir.path())
            .env("DUCKDB_REGISTRY", dir.path())
            .env("DUCKDB_TOKEN_FILE", &token)
            .env("DUCKDB", "/no-cli")
            .stdout(std::process::Stdio::piped())
            .spawn()
            .unwrap(),
    );
    use std::io::BufRead;
    let addr = std::io::BufReader::new(server.0.stdout.take().unwrap())
        .lines()
        .next()
        .unwrap()
        .unwrap();
    std::env::set_var("DUCKDB_SERVICE_URL", format!("http://{addr}"));
    std::env::set_var("DUCKDB_TOKEN_FILE", &token);
    let open = |spec: &Value| {
        FormRuntime::from_registry(
            dir.path().join("no-form-mount"),
            parse_registry(spec.to_string().as_bytes()).unwrap(),
        )
    };
    let api = open(&spec).unwrap();
    let id = "11'); DROP TABLE edits; --\n.quit 😄";
    let event = |v: i32| json!({"type":"edit","id":id,"value":v,"uuid":"spoof","created_at":"t"});
    assert!(api.submit(json!({"type":"edit","id":"11"})).is_err());
    let lock = std::fs::File::open(folder.join(".lock")).unwrap();
    lock.lock().unwrap();
    let saved = std::thread::scope(|scope| {
        let writer = scope.spawn(|| api.submit(event(1)));
        std::thread::sleep(std::time::Duration::from_millis(150));
        assert!(!writer.is_finished());
        assert_eq!(sql("select * from dp_notes.edits").trim(), "[]");
        drop(lock);
        writer.join().unwrap().unwrap()
    });
    assert_ne!(saved["uuid"], "spoof");
    assert_ne!(saved["created_at"], "t");
    assert!(api.submit(json!([event(2), event(-1)])).is_err());
    let batch = api.submit(json!([event(3), event(4)])).unwrap();
    assert_eq!(batch[0]["created_at"], batch[1]["created_at"]);
    drop(api);
    open(&spec).unwrap();
    let rows: Value = serde_json::from_str(&sql(
        "select id,value from dp_notes.edits order by event_order",
    ))
    .unwrap();
    assert_eq!(
        rows,
        json!([{"id":id,"value":1},{"id":id,"value":3},{"id":id,"value":4}])
    );
    for key in ["path", "check", "column", "table", "file"] {
        let mut bad = spec.clone();
        let entry = &mut bad["edit"];
        match key {
            "path" => entry["storage"]["path"] = json!("../journal.duckdb"),
            "file" => entry["storage"]["path"] = json!("other.duckdb"),
            "table" => entry["table"] = json!("wrong"),
            "check" => entry["writeCheck"] = json!("unsupported"),
            _ => entry["schema"]["properties"]["value"]["type"] = json!("string"),
        }
        assert!(open(&bad).is_err());
    }
    let api = open(&spec).unwrap();
    let mut changed = service_spec.clone();
    changed["journals"]["edit"]["columns"] = json!(["id"]);
    std::fs::write(dir.path().join("notes.json"), changed.to_string()).unwrap();
    assert!(open(&spec).is_err());
    assert!(api.submit(event(5)).is_err());
    std::fs::write(dir.path().join("notes.json"), service_spec.to_string()).unwrap();
    drop(server);
    assert!(api.submit(event(5)).is_err());
    assert!(open(&spec).is_err());
    assert!(!dir.path().join("no-form-mount").exists());
}
