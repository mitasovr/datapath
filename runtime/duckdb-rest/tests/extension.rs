//! Run after building the library and packaging it in the same Cargo profile.
use std::{env, fs, process::Command};

#[test]
fn loads_rust_cdylib_without_relinking() {
    let dir = env::current_exe().unwrap();
    let profile = dir.parent().unwrap().parent().unwrap();
    let lib = profile.join(format!(
        "{}datapath_rest{}",
        env::consts::DLL_PREFIX,
        env::consts::DLL_SUFFIX
    ));
    let bytes = fs::read(lib).expect("cargo build --lib must produce a Rust cdylib");
    let extension = profile.parent().unwrap().join("rest.duckdb_extension");
    let packaged = fs::read(&extension).unwrap();
    assert!(packaged.starts_with(&bytes));
    assert_eq!(packaged.len(), bytes.len() + 534);
    let output = Command::new(env::var("DUCKDB").unwrap_or_else(|_| "duckdb".into()))
        .args([
            "-no-agent",
            "-unsigned",
            "-init",
            "/dev/null",
            "-csv",
            "-noheader",
            "-c",
        ])
        .arg(format!(
            "LOAD '{}'; SELECT count(*) FROM duckdb_functions() WHERE function_name='rest_scan';",
            extension.display().to_string().replace('\'', "''")
        ))
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), "1");
}
