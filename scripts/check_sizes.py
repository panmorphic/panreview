#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = []
# ///
"""Keep files small enough to read: 600 lines for a Python module, 400 for a Vue component."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMITS = (("panreview", "*.py", 600), ("ui/src", "*.vue", 400))


def main() -> int:
    over = []
    for folder, pattern, limit in LIMITS:
        for path in sorted((ROOT / folder).rglob(pattern)):
            lines = len(path.read_bytes().splitlines())
            if lines > limit:
                over.append(f"{path.relative_to(ROOT)}: {lines} lines (limit {limit})")
    print("\n".join(over) or "check_sizes: every file is within its limit")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
