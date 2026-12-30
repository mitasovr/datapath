#!/usr/bin/env python3
"""Build the minimal Datapath distribution archive installed by Homebrew."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tarfile


REPOSITORY = Path(__file__).resolve().parents[1]


def git_files(*paths: str) -> list[Path]:
    result = subprocess.run(
        [
            "git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
            "--", *paths,
        ],
        cwd=REPOSITORY,
        text=True,
        capture_output=True,
        check=True,
    )
    return [
        path for line in result.stdout.split("\0")
        if line and (path := REPOSITORY / line).exists()
    ]


def distribution_files() -> list[Path]:
    return git_files("runtime", "examples", "skills", "LICENSE", "THIRD_PARTY_NOTICES.md")


def build_archive(version: str, output: Path):
    prefix = f"datapath-{version}"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as archive:
        for path in distribution_files():
            relative = path.relative_to(REPOSITORY)
            arcname = f"{prefix}/{relative}"
            archive.add(path, arcname=arcname)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build_archive(args.version, args.output.resolve())
    print(f"Built release archive at {args.output.resolve()}")


if __name__ == "__main__":
    main()
