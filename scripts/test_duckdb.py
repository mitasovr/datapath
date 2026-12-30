"""Exercise the actual CLI, extension, NDC, dbt adapter and Form API journal."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REST = ROOT / "runtime/duckdb-rest"


def main():
    env = os.environ.copy()
    sdk = Path(env.get("DUCKDB_INCLUDE", REST / "target/sdk")).resolve()
    env["DUCKDB_INCLUDE"] = str(sdk)
    cli = shutil.which(env.get("DUCKDB", str(sdk / "duckdb")))
    if not cli:
        raise SystemExit("Install the DuckDB 2.0.1 CLI and SDK as described in docs/duckdb-rest.md")
    env["DUCKDB"] = str(Path(cli).resolve())
    env["DUCKDB_SERVICE_BIN"] = str(REST / "target/debug/query")
    env.setdefault("DATAPATH_DUCKDB_DBT", str(REST / "target/dbt/bin/dbt"))
    if not shutil.which(env["DATAPATH_DUCKDB_DBT"]):
        raise SystemExit("Set DATAPATH_DUCKDB_DBT to dbt with dbt-duckdb (docs/duckdb-rest.md)")
    for command in (
        ["cargo", "build", "--locked"],
        [str(REST / "target/debug/package")],
        ["cargo", "test", "--locked"],
        ["cargo", "test", "--locked", "--manifest-path", str(ROOT / "runtime/rust/Cargo.toml"),
         "-p", "datapath-form-core", "--test", "duckdb", "--", "--include-ignored"],
        [str(Path(env["DATAPATH_DUCKDB_DBT"]).with_name("python")), "-m", "unittest", "discover",
         "-s", str(ROOT / "runtime/data/tests"), "-p", "test_managed_dbt.py", "-v"],
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
    ):
        subprocess.run(command, cwd=REST, env=env, check=True)


if __name__ == "__main__":
    main()
