#!/usr/bin/env python3
"""Render the Homebrew formula for one immutable GitHub release."""

import argparse
from pathlib import Path


parser = argparse.ArgumentParser()
parser.add_argument("--repository", required=True)
parser.add_argument("--version", required=True)
parser.add_argument("--sha256", required=True)
parser.add_argument("--dockerhub-namespace", required=True)
parser.add_argument("--output", required=True, type=Path)
args = parser.parse_args()

template = Path("packaging/homebrew/datapath.rb.template").read_text()
formula = (
    template.replace("@REPOSITORY@", args.repository)
    .replace("@VERSION@", args.version)
    .replace("@SHA256@", args.sha256)
    .replace("@DOCKERHUB_NAMESPACE@", args.dockerhub_namespace)
)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(formula)
print(f"Rendered {args.output}")

