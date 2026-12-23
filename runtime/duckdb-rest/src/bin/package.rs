//! Append DuckDB's unsigned extension metadata to the Cargo-built cdylib.
use anyhow::{ensure, Context, Result};
use std::{env, fs, process::Command};

fn main() -> Result<()> {
    let output = Command::new(env::var_os("DUCKDB").unwrap_or_else(|| "duckdb".into()))
        .args([
            "-no-agent",
            "-init",
            "/dev/null",
            "-csv",
            "-noheader",
            "-c",
            "PRAGMA platform; SELECT version()",
        ])
        .output()
        .context("set DUCKDB to the DuckDB 2.0.1 CLI")?;
    ensure!(
        output.status.success(),
        "DuckDB CLI failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = std::str::from_utf8(&output.stdout)?;
    let mut lines = stdout.lines();
    let platform = lines.next().context("missing DuckDB platform")?;
    ensure!(lines.next() == Some("v2.0.1"), "requires DuckDB 2.0.1");

    let exe = env::current_exe()?;
    let profile = exe.parent().context("missing Cargo profile directory")?;
    let library = profile.join(format!(
        "{}datapath_rest{}",
        env::consts::DLL_PREFIX,
        env::consts::DLL_SUFFIX
    ));
    let mut bytes = fs::read(library).context("run cargo build --lib first")?;
    // DuckDB scripts/append_metadata.cmake: reversed fields and a blank signature.
    bytes.extend_from_slice(b"\x00\x93\x04\x10duckdb_signature\x80\x04");
    for field in [
        "",
        "",
        "",
        "C_STRUCT_UNSTABLE",
        concat!("v", env!("CARGO_PKG_VERSION")),
        "v2.0.1",
        platform,
        "4",
    ] {
        ensure!(field.len() <= 32, "invalid metadata field");
        let mut slot = [0; 32];
        slot[..field.len()].copy_from_slice(field.as_bytes());
        bytes.extend_from_slice(&slot);
    }
    bytes.extend_from_slice(&[0; 256]);
    let path = profile
        .parent()
        .context("missing target directory")?
        .join("rest.duckdb_extension");
    let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
    fs::write(&tmp, bytes)?;
    fs::rename(tmp, &path)?;
    println!("{}", path.display());
    Ok(())
}
