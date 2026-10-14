#!/usr/bin/env python3
"""Validate repository Agent Skills and their local references."""

from __future__ import annotations

import re
from pathlib import Path
import sys

import yaml


REPOSITORY = Path(__file__).resolve().parents[1]
SKILLS = REPOSITORY / "skills"
REFERENCE = re.compile(r"\[[^]]+\]\((references/[^)]+)\)")
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate_skill(skill: Path):
    source = skill / "SKILL.md"
    if not source.is_file():
        raise ValueError(f"Missing SKILL.md: {skill}")
    content = source.read_text()
    if not content.startswith("---\n") or "\n---\n" not in content[4:]:
        raise ValueError(f"Invalid YAML frontmatter: {source}")
    frontmatter_text, body = content[4:].split("\n---\n", 1)
    frontmatter = yaml.safe_load(frontmatter_text)
    name = frontmatter.get("name") if isinstance(frontmatter, dict) else None
    description = frontmatter.get("description") if isinstance(frontmatter, dict) else None
    if name != skill.name or not NAME.fullmatch(name or ""):
        raise ValueError(f"Skill name must match its directory: {skill}")
    if not isinstance(description, str) or not description.strip():
        raise ValueError(f"Skill requires a description: {source}")
    for relative in REFERENCE.findall(body):
        if not (skill / relative).is_file():
            raise ValueError(f"Missing skill reference {relative}: {source}")


def main():
    skills = sorted(path for path in SKILLS.iterdir() if path.is_dir())
    if not skills:
        raise ValueError("No skills found")
    for skill in skills:
        validate_skill(skill)
        print(f"Valid skill: {skill.name}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
