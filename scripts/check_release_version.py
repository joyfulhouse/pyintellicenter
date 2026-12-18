#!/usr/bin/env python3
"""Fail unless a release tag is exactly ``v`` + the project version.

publish.yml runs this before building, so a GitHub release whose tag does not
match ``pyproject.toml`` (and ``__version__``) never reaches TestPyPI or PyPI.

Usage: python scripts/check_release_version.py [--root DIR] -- v0.5.0b2
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_INIT_VERSION = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when the tag matches, 1 otherwise."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="Release tag, e.g. v0.5.0b2")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)

    version = tomllib.loads((args.root / "pyproject.toml").read_text())["project"]["version"]
    expected = f"v{version}"
    if args.tag != expected:
        print(
            f"error: release tag {args.tag!r} does not match project version "
            f"{version!r} (expected tag {expected!r})",
            file=sys.stderr,
        )
        return 1
    init = (args.root / "src" / "pyintellicenter" / "__init__.py").read_text()
    match = _INIT_VERSION.search(init)
    if match is None or match.group(1) != version:
        found = match.group(1) if match else None
        print(
            f"error: __version__ {found!r} does not match project version {version!r}",
            file=sys.stderr,
        )
        return 1
    print(f"release tag {args.tag} matches project version {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
