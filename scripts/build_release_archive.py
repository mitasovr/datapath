#!/usr/bin/env python3
"""Build the minimal Datapath distribution archive installed by Homebrew."""

from __future__ import annotations

import argparse
from io import BytesIO
import json
import os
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


def snapshot_project(manifest: Path):
    """Resolve example resource links for a copy of the example that can move."""
    project = manifest.parent
    shared = REPOSITORY / ".datapath/resources"
    document = json.loads(manifest.read_text())
    snapshots = {}
    for entry in document["resources"]:
        resource = (project / entry["path"]).resolve()
        if resource.is_relative_to(project.parent):
            entry["path"] = os.path.relpath(resource, project)
            continue

        if resource.parent != shared or not (resource / "index.json").is_file():
            raise ValueError(f"{manifest} links to a resource outside the repository resources: {entry['path']}")
        destination = project / "resources" / resource.name
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"{manifest} cannot snapshot {resource}: {destination} already exists")
        for path in git_files(str(resource.relative_to(REPOSITORY))):
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"{manifest} cannot snapshot non-regular resource file {path}")
            snapshots[destination / path.relative_to(resource)] = path
        entry["path"] = destination.relative_to(project).as_posix()
    return json.dumps(document, indent=2, ensure_ascii=False).encode() + b"\n", snapshots


def build_archive(version: str, output: Path):
    prefix = f"datapath-{version}"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as archive:
        for path in distribution_files():
            relative = path.relative_to(REPOSITORY)
            arcname = f"{prefix}/{relative}"
            if relative.parts[0] == "examples" and relative.parts[-2:] == (".datapath", "project.json"):
                manifest, snapshots = snapshot_project(path)
                metadata = archive.gettarinfo(path, arcname)
                metadata.size = len(manifest)
                archive.addfile(metadata, BytesIO(manifest))
                for destination, source in snapshots.items():
                    archive.add(source, arcname=f"{prefix}/{destination.relative_to(REPOSITORY)}")
            else:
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
