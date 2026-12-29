"""Prepare the four shop compositions in a fresh directory, without launching Datapath."""

import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from runtime.contracts.resource_manifest import validate_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for the roots and versioned store")
    args = parser.parse_args()
    packages = args.destination
    source = Path(__file__).resolve().parent / ".datapath/resources"
    if packages.resolve().is_relative_to(source.resolve()):
        parser.error("Choose a destination outside the resource directory.")
    shop = source / "shop"
    manifest = json.loads((shop / "index.json").read_text())
    try:
        validate_package(manifest)
    except ValueError as error:
        parser.error(str(error))
    pins = manifest["dependencies"]
    try:
        packages.mkdir(parents=True)
    except FileExistsError:
        parser.error(f"{packages} already exists. Choose a new directory.")

    for name in ("basket", "offers"):
        shutil.copytree(source / name, packages / "store" / name / pins[name])
    for variant, providers in (("none", ()), ("basket", ("basket",)),
                               ("offers", ("offers",)), ("both", ("basket", "offers"))):
        root = packages / variant
        shutil.copytree(shop, root)
        config = {**manifest, "dependencies": {name: pins[name] for name in providers}}
        (root / "index.json").write_text(json.dumps(config, indent=2) + "\n")


if __name__ == "__main__":
    main()
