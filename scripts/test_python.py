#!/usr/bin/env python3
"""Run Python tests and emit all supported coverage report formats."""

from pathlib import Path
import shutil
import subprocess
import sys


REPOSITORY = Path(__file__).resolve().parents[1]
RESULTS = REPOSITORY / "test-results/coverage/python"


def run(*arguments):
    subprocess.run(arguments, cwd=REPOSITORY, check=True)


def main():
    shutil.rmtree(RESULTS, ignore_errors=True)
    RESULTS.mkdir(parents=True)
    run(sys.executable, "-m", "coverage", "erase")
    run(
        sys.executable,
        "-m",
        "coverage",
        "run",
        "runtime/tests/run_python_tests.py",
    )
    run(sys.executable, "-m", "coverage", "report")
    run(sys.executable, "-m", "coverage", "html")
    run(sys.executable, "-m", "coverage", "xml")
    run(sys.executable, "-m", "coverage", "json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
