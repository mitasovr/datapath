#!/usr/bin/env python3
"""Render one stable Markdown summary from Python and frontend coverage JSON."""

import argparse
import json
from pathlib import Path


def percentage(covered, total):
    return 100.0 if total == 0 else covered / total * 100


def python_metrics(path):
    totals = json.loads(path.read_text())["totals"]
    return {
        "lines": (totals["covered_lines"], totals["num_statements"]),
        "branches": (totals["covered_branches"], totals["num_branches"]),
    }


def frontend_metrics(path):
    files = json.loads(path.read_text())
    statements = covered_statements = branches = covered_branches = 0
    for value in files.values():
        statement_counts = value.get("s", {}).values()
        branch_counts = [count for counts in value.get("b", {}).values() for count in counts]
        statements += len(value.get("s", {}))
        covered_statements += sum(count > 0 for count in statement_counts)
        branches += len(branch_counts)
        covered_branches += sum(count > 0 for count in branch_counts)
    return {
        "lines": (covered_statements, statements),
        "branches": (covered_branches, branches),
    }


def row(label, metrics):
    lines = metrics["lines"]
    branches = metrics["branches"]
    return (
        f"| {label} | {lines[0]}/{lines[1]} ({percentage(*lines):.1f}%) "
        f"| {branches[0]}/{branches[1]} ({percentage(*branches):.1f}%) |"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--frontend", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    content = "\n".join([
        "# Coverage report",
        "",
        "| Environment | Statements | Branches |",
        "| --- | ---: | ---: |",
        row("Python runtime", python_metrics(args.python)),
        row("Frontend contracts and loader", frontend_metrics(args.frontend)),
        "",
    ])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content)
    print(content)


if __name__ == "__main__":
    main()
