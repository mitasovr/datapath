"""Build an unsigned DuckDB 2.0.1 C API v2 extension with the matching SDK."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

os.chdir(Path(__file__).resolve().parent)
cli = os.environ.get("DUCKDB", "duckdb")
sdk = Path(os.environ["DUCKDB_INCLUDE"])
platform, version = subprocess.check_output(
    [cli, "-no-agent", "-init", os.devnull, "-csv", "-noheader", "-c",
     "PRAGMA platform; SELECT version()"], text=True
).splitlines()
if version != "v2.0.1":
    sys.exit("Requires DuckDB CLI and headers from v2.0.1")
# v2 has an unstable ABI. Refuse mismatched headers even when the CLI matches.
for header, digest in {
    "duckdb_v2.h": "29da1359d15bb473faf14ceb781a2a2259ac3749311f79516588b13006772278",
    "duckdb_extension_v2.h": "eee01b7cab77b72343ee10e404ebd7590b523f41cf887168ccd51266b0bfbd31",
}.items():
    if hashlib.sha256((sdk / header).read_bytes()).hexdigest() != digest:
        sys.exit(f"Expected official v2.0.1 {header}")
if sys.platform == "darwin":
    host = subprocess.check_output(["sw_vers", "-productVersion"], text=True).strip()
    os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET", host.split(".")[0] + ".0")
subprocess.run(["cargo", "build", "--locked"], check=True)
out = Path("target/rest.duckdb_extension")
libs = (["-framework", "Security", "-framework", "CoreFoundation", "-framework", "SystemConfiguration"]
        if sys.platform == "darwin" else ["-ldl", "-lpthread", "-lm"])
subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra",
                "-fPIC", "-shared", "-isystem", sdk, "adapter.cpp", "target/debug/libdatapath_rest.a",
                *libs, "-o", out], check=True)
# DuckDB scripts/append_metadata.cmake: reversed 32-byte fields and empty signature.
with out.open("ab") as f:
    f.write(b"\x00\x93\x04\x10duckdb_signature\x80\x04")
    for field in ("", "", "", "C_STRUCT_UNSTABLE", "v0.1.0", version, platform, "4"):
        f.write(field.encode().ljust(32, b"\0"))
    f.write(bytes(256))
print(out.resolve())
