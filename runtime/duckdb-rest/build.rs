use sha2::{Digest, Sha256};
use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=DUCKDB_INCLUDE");
    let sdk = env::var_os("DUCKDB_INCLUDE")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("target/sdk"));
    let sdk = sdk.canonicalize().expect("resolve DuckDB SDK");
    // Only the service links the shared engine. dbt and CLI continue to load
    // a standalone extension using the host-provided v2 function table.
    println!("cargo:rustc-link-arg-bin=query=-L{}", sdk.display());
    println!("cargo:rustc-link-arg-bin=query=-lduckdb");
    println!(
        "cargo:rustc-link-arg-bin=query=-Wl,-rpath,{}",
        sdk.display()
    );
    bindgen::Builder::default()
        .header(sdk.join("duckdb.h").to_string_lossy())
        .allowlist_function("duckdb_(library_version|open_ext|close|connect|disconnect|interrupt|create_config|destroy_config|set_config|free|query|destroy_result|result_error|prepare|destroy_prepare|bind_null|bind_int64|bind_double|bind_varchar_length|execute_prepared|execute_prepared_streaming|fetch_chunk|destroy_data_chunk|data_chunk_get_size|data_chunk_get_vector|vector_get_data|string_t_data|string_t_length)")
        .generate_comments(false)
        .generate().expect("generate embedded DuckDB C bindings")
        .write_to_file(PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("engine.rs")).unwrap();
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
