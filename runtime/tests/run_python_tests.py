#!/usr/bin/env python3
"""Run every Python test suite in one process for unified coverage."""

from pathlib import Path
import sys
import unittest


REPOSITORY = Path(__file__).resolve().parents[2]


def main():
    sys.path.insert(0, str(REPOSITORY))
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for directory in (
        REPOSITORY / "runtime/cli/tests",
        REPOSITORY / "runtime/data/tests",
        REPOSITORY / "scripts/tests",
    ):
        if directory.is_dir():
            suite.addTests(loader.discover(str(directory)))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
