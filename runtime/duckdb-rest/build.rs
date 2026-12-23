use sha2::{Digest, Sha256};
use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=DUCKDB_INCLUDE");
    let sdk = env::var_os("DUCKDB_INCLUDE")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("target/sdk"));
    // The v2 function table isn't stable. Reject any other layout before generating Rust.
    for (name, expected) in [
        (
            "duckdb_v2.h",
            "29da1359d15bb473faf14ceb781a2a2259ac3749311f79516588b13006772278",
        ),
        (
            "duckdb_extension_v2.h",
            "eee01b7cab77b72343ee10e404ebd7590b523f41cf887168ccd51266b0bfbd31",
        ),
    ] {
        let path = sdk.join(name);
        println!("cargo:rerun-if-changed={}", path.display());
        let bytes =
            fs::read(path).expect("set DUCKDB_INCLUDE to the official DuckDB 2.0.1 headers");
        assert_eq!(
            format!("{:x}", Sha256::digest(bytes)),
            expected,
            "wrong version of {name}"
        );
    }
    bindgen::Builder::default()
        .header(sdk.join("duckdb_extension_v2.h").to_string_lossy())
        .clang_arg("-DDUCKDB_V2_API_ALLOW_UNSTABLE=1")
        .allowlist_type("duckdb_ext_api_v2")
        .allowlist_type("duckdb_v2_extension_input")
        .prepend_enum_name(false)
        .generate_comments(false)
        .derive_debug(false)
        .generate()
        .expect("generate DuckDB C API v2 types")
        .write_to_file(PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("duckdb.rs"))
        .unwrap();
}
