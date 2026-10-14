#!/usr/bin/env python3
"""Verify that a release tag matches the CLI version."""

import ast
from pathlib import Path
import sys


def cli_version():
    source = Path("runtime/cli/datapath.py").read_text()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "VERSION":
                    return ast.literal_eval(node.value)
    raise RuntimeError("VERSION was not found in runtime/cli/datapath.py")


expected = sys.argv[1]
actual = cli_version()
if actual != expected:
    raise SystemExit(f"Release version {expected} does not match CLI version {actual}")
print(f"Release version {actual} is consistent.")

