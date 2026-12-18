#!/usr/bin/env python3
"""Propagate connector signals as errors even when PyAirbyte accepts SIGTERM."""
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    target = Path(os.environ.pop("DATAPATH_SOURCE_EXECUTABLE"))
    os.environ["PATH"] = str(target.parent) + os.pathsep + os.environ["PATH"]
    status = subprocess.run([target, *sys.argv[1:]]).returncode
    sys.exit(status if status >= 0 else 1)
