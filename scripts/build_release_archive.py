#!/usr/bin/env python3
"""Build the minimal Datapath distribution archive installed by Homebrew."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tarfile


REPOSITORY = Path(__file__).resolve().parents[1]


def distribution_files() -> list[Path]:
    result = subprocess.run(
        [
            "git", "ls-files", "--cached", "--others", "--exclude-standard",
            "runtime", "examples", "skills", "LICENSE", "THIRD_PARTY_NOTICES.md",
        ],
        cwd=REPOSITORY,
        text=True,
        capture_output=True,
        check=True,
    )
    return [
        path for line in result.stdout.splitlines()
        if line and (path := REPOSITORY / line).exists()
    ]


def build_archive(version: str, output: Path):
    prefix = f"datapath-{version}"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as archive:
        for path in distribution_files():
            archive.add(path, arcname=f"{prefix}/{path.relative_to(REPOSITORY)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build_archive(args.version, args.output.resolve())
    print(f"Built release archive at {args.output.resolve()}")


if __name__ == "__main__":
    main()
