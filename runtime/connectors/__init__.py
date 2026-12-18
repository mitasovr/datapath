"""Trusted CDK entry points shipped with Datapath. Resources select only a key."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .source_sqlite import contract


@dataclass(frozen=True)
class Connector:
    executable: Path
    validate_entry: Callable
    prepare_config: Callable
    default_namespace: str | None = None


REGISTRY = {
    "source-sqlite": Connector(
        Path(__file__).resolve().parent / "source_sqlite/source.py",
        contract.validate_entry, contract.prepare_config, default_namespace="main",
    ),
}


def lookup(spec):
    if (not isinstance(spec, dict) or set(spec) != {"type"}
            or not isinstance(spec["type"], str) or spec["type"] not in REGISTRY):
        raise ValueError("Unknown packaged Airbyte source")
    return REGISTRY[spec["type"]]
