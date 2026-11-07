#!/usr/bin/env python3
"""Run Datapath checks and retain comparable release readiness reports."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from render_coverage_summary import frontend_metrics, python_metrics

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
FAST = {
    "python": [[PYTHON, "scripts/test_python.py"]],
    "rust": [["cargo", "test", "--workspace", "--locked", "--manifest-path", "runtime/rust/Cargo.toml"]],
    "frontend": [["pnpm", "--dir", "runtime/frontend", "test:coverage"]],
    "frontend-build": [
        ["pnpm", "--dir", "runtime/frontend", "typecheck"],
        ["pnpm", "--dir", "runtime/frontend", "build"],
    ],
    "contracts": [
        [PYTHON, "runtime/cli/datapath.py", "validate", "--project", "examples/ui-vega/.datapath"],
        [PYTHON, "scripts/validate_skills.py"],
    ],
}
RELEASE = {
    **FAST,
    "compose-config": [["env", "STEAMPIPE_DATABASE_PASSWORD=test", "NDC_DATABASE_PASSWORD=test",
                        "docker", "compose", "-f", "runtime/data/compose.yaml", "config", "--quiet"]],
    "docker-e2e": [[PYTHON, "scripts/test_docker_acceptance.py"]],
    "archive-e2e": [[PYTHON, "scripts/test_release_archive.py"]],
    "browser-e2e": [[PYTHON, "scripts/test_docker_acceptance.py", "--browser"]],
}
SCENARIOS = {
    "docker-e2e": ("inventory", "banking", "ui-revision", "restart-persistence"),
    "archive-e2e": ("archive-install", "inventory", "banking"),
    "browser-e2e": (
        "browser-pdf", "browser-corrupt-pdf", "upgrade-failed-candidate",
        "upgrade-populated-candidate", "browser-format-onboarding", "browser-known-xls",
    ),
}


def assess(results, required):
    states = [results.get(name, {}).get("status") for name in required]
    passed = states.count("pass")
    status = "fail" if "fail" in states else "pass" if passed == len(states) else "incomplete"
    return {"status": status, "passed": passed, "required": len(states),
            "score": round(100 * passed / len(states), 2)}


def delta(current, previous):
    if current is None or previous is None or not current[1] or not previous[1]:
        return None
    return {"points": round(100 * (current[0] / current[1] - previous[0] / previous[1]), 2),
            "total_change": current[1] - previous[1]}


def test_counts(name, output):
    if name in SCENARIOS:
        observed = set(re.findall(r"^PASS ([\w-]+)$", output, re.M))
        expected = SCENARIOS[name]
        return {"passed": sum(scenario in observed for scenario in expected), "required": len(expected)}
    if name == "rust":
        results = re.findall(r"test result: .*? (\d+) passed; (\d+) failed; (\d+) ignored;", output)
        if results:
            passed, failed, skipped = (sum(map(int, values)) for values in zip(*results))
            return {"executed": passed + failed, "failed": failed, "skipped": skipped}
    if name == "python":
        match = re.search(r"^Ran (\d+) tests? in ", output, re.M)
        if match:
            return {"executed": int(match[1])}
    if name == "frontend":
        summary = re.sub(r"\x1b\[[0-9;]*m", "", output)
        match = re.search(r"^\s*Tests\s+.*?\((\d+)\)\s*$", summary, re.M)
        if match:
            return {"executed": int(match[1])}
    return {}


def execute(name, commands, folder):
    print(f"Running {name} (log: {folder / (name + '.log')})", flush=True)
    started = time.monotonic()
    status = "pass"
    log = folder / f"{name}.log"
    with log.open("w") as stream:
        for command in commands:
            try:
                result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                        env={**os.environ, "PYTHONUNBUFFERED": "1"})
            except OSError as error:
                print(error, file=stream)
                status = "unavailable"
                break
            if result.returncode:
                status = "fail"
                break
    counts = test_counts(name, log.read_text(errors="replace"))
    if status == "pass" and name in SCENARIOS and counts["passed"] != counts["required"]:
        status = "fail"
    return {"status": status, "seconds": round(time.monotonic() - started, 2),
            "tests": counts, "log": log.name}


def coverage(name, started):
    paths = {
        "python": ("python/coverage.json", python_metrics),
        "frontend": ("frontend/coverage-final.json", frontend_metrics),
    }
    if name not in paths:
        return {}
    relative, read = paths[name]
    path = ROOT / "test-results/coverage" / relative
    if not path.is_file() or path.stat().st_mtime < started:
        return {}
    try:
        metrics = read(path)
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    metrics["statements"] = metrics.pop("lines")
    return metrics


def rust_coverage(path):
    totals = json.loads(path.read_text())["data"][0]["totals"]
    return {kind: (totals[kind]["covered"], totals[kind]["count"])
            for kind in ("lines", "branches") if kind in totals and totals[kind]["count"]}


def coverage_cell(pair, comparison):
    if not pair or not pair[1]:
        return "—"
    text = f"{pair[0]}/{pair[1]} ({100 * pair[0] / pair[1]:.2f}%)"
    if comparison:
        text += f", {comparison['points']:+.2f} pp"
        if comparison["total_change"]:
            text += f", denominator {comparison['total_change']:+d}"
    return text


def render(report):
    assessment = report["overall"]
    lines = [
        "# Datapath test report", "",
        f"Overall: **{assessment['status']}**, {assessment['passed']}/{assessment['required']} "
        f"release checks passed ({assessment['score']:.2f}%).",
        f"Baseline: {report['baseline'] or 'none'}.", "",
        "| Suite | Result | Previous | Tests run | Statements | Lines | Branches | Seconds |",
        "| --- | --- | --- | ---: | --- | --- | --- | ---: |",
    ]
    for name, item in report["suites"].items():
        metrics = item.get("coverage", {})
        changes = item.get("coverage_delta", {})
        tests = item.get("tests", {})
        count = tests.get("executed")
        if "required" in tests:
            count = f"{tests['passed']}/{tests['required']} scenarios"
        if count is not None and "test_count_delta" in item:
            count = f"{count} ({item['test_count_delta']:+d})"
        lines.append(
            f"| {name} | {item['status']} | {item.get('previous_status', '—')} | "
            f"{count if count is not None else '—'} | "
            f"{coverage_cell(metrics.get('statements'), changes.get('statements'))} | "
            f"{coverage_cell(metrics.get('lines'), changes.get('lines'))} | "
            f"{coverage_cell(metrics.get('branches'), changes.get('branches'))} | {item.get('seconds', '—')} |"
        )
    lines.append("\nA dash means no measurement. Overall score is check completion, separate from code coverage.")
    measured = report["measured_coverage"]
    if measured:
        lines.append("Combined coverage of measured suites only (Python and frontend).")
        for kind, pair in measured.items():
            lines.append(f"- {kind.title()}: {coverage_cell(pair, report['measured_coverage_delta'][kind])}")
    if report["overall_delta"] is not None:
        lines.append(f"Release check completion: {report['overall_delta']['points']:+.2f} pp vs baseline.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("fast", "full"), default="full")
    parser.add_argument("--baseline", type=Path, help="Compare to this report.json")
    parser.add_argument("--rust-coverage", action="store_true", help="Measure Rust lines with cargo llvm-cov")
    parser.add_argument("--output", type=Path, default=ROOT / "test-results/runs")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    history = sorted(args.output.glob(f"{args.profile}-*/report.json"))
    baseline = args.baseline or (history[-1] if history else None)
    previous = json.loads(baseline.read_text()) if baseline else {}
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = args.output / f"{args.profile}-{name}"
    folder.mkdir()
    selected = FAST if args.profile == "fast" else RELEASE
    results = {}
    rust_output = (folder / "rust-coverage.json").resolve()
    for suite in RELEASE:
        if suite not in selected:
            results[suite] = {"status": "not_run"}
            continue
        commands = selected[suite]
        if suite == "rust" and args.rust_coverage:
            commands = [["cargo", "llvm-cov", *commands[0][2:], "--json", "--summary-only",
                         "--output-path", str(rust_output)]]
        with tempfile.TemporaryDirectory(prefix="datapath-test-") as state:
            if suite == "contracts":
                commands = commands + [[PYTHON, "runtime/data/scripts/manage.py", "compile",
                                        "--project", "examples/ui-vega/.datapath", "--state", state]]
            started = time.time()
            item = execute(suite, commands, folder)
            item["coverage"] = coverage(suite, started)
            if suite == "rust" and args.rust_coverage and item["status"] == "pass":
                item["coverage"] = rust_coverage(rust_output)
        earlier = previous.get("suites", {}).get(suite, {})
        if earlier:
            item["previous_status"] = earlier["status"]
            before = earlier.get("tests", {}).get("executed")
            after = item["tests"].get("executed")
            if before is not None and after is not None:
                item["test_count_delta"] = after - before
            item["coverage_delta"] = {
                key: delta(value, earlier.get("coverage", {}).get(key))
                for key, value in item["coverage"].items()
            }
        results[suite] = item
    overall = assess(results, RELEASE)
    earlier = previous.get("overall")
    measured = {}
    contributors = []
    for suite in ("python", "frontend"):
        if metrics := results[suite].get("coverage"):
            contributors.append(suite)
            for kind, (covered, total) in metrics.items():
                before_covered, before_total = measured.get(kind, (0, 0))
                measured[kind] = (before_covered + covered, before_total + total)
    report = {"profile": args.profile, "baseline": str(baseline) if baseline else None,
              "overall": overall, "suites": results, "overall_delta": delta(
                  (overall["passed"], overall["required"]),
                  (earlier["passed"], earlier["required"])
                  if earlier and set(previous.get("suites", {})) == set(results) else None,
              ), "coverage_contributors": contributors, "measured_coverage": measured,
              "measured_coverage_delta": {
                  kind: delta(pair, previous.get("measured_coverage", {}).get(kind))
                  if contributors == previous.get("coverage_contributors") else None
                  for kind, pair in measured.items()
              }}
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    summary = render(report)
    (folder / "report.md").write_text(summary)
    print(summary, f"Reports: {folder}")
    return 0 if all(results[name]["status"] == "pass" for name in selected) else 1


if __name__ == "__main__":
    raise SystemExit(main())
