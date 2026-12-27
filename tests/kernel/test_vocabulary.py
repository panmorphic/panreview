"""Kernel code under panreview/ contains no domain vocabulary."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
KERNEL_ROOT = REPO_ROOT / "panreview"

BANNED_WORDS = (
    "paper",
    "review",
    "reviewer",
    "manuscript",
    "conference",
    "venue",
    "submission",
    "rebuttal",
    "meta_review",
    "pc_chair",
    "author",
    "grade",
)

# A word matches when it is not glued to other letters or digits. Underscores and
# camelCase humps count as separators, so `paper_id` and `PaperView` both match
# while `preview`, `upgrade` and `authorization` do not.
_BANNED_RE = re.compile(
    r"(?<![a-z0-9])("
    + "|".join(re.escape(w) for w in sorted(BANNED_WORDS, key=len, reverse=True))
    + r")s?(?![a-z0-9])",
    re.IGNORECASE,
)
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def find_violations(root: Path) -> list[str]:
    """Return `path:line: word` for every banned word in Python files under root."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root.parent).as_posix()
        if rel.startswith("panreview/apps/"):
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in _BANNED_RE.finditer(_CAMEL_RE.sub(" ", line.replace("PanReview", ""))):
                found.append(f"{rel}:{lineno}: {match.group(0)}")
    return found


def test_kernel_has_no_domain_vocabulary() -> None:
    violations = find_violations(KERNEL_ROOT)
    assert not violations, "Domain vocabulary in kernel code:\n" + "\n".join(violations)


def test_scan_catches_planted_word(tmp_path: Path) -> None:
    root = tmp_path / "panreview"
    root.mkdir()
    (root / "clean.py").write_text("def preview(upgrade, authorization):\n    return None\n")
    (root / "planted.py").write_text("x = 1\nassigned_reviewer = None  # who reads it\n")
    assert find_violations(root) == ["panreview/planted.py:2: reviewer"]


@pytest.mark.parametrize(
    "text",
    [
        "paper_id",
        "PaperView",
        "reviewId",
        "REVIEWS",
        "pc_chair",
        "meta_review",
        "grades",
        "the authors",
    ],
)
def test_scan_matches_identifier_and_plural_forms(text: str) -> None:
    assert _BANNED_RE.search(_CAMEL_RE.sub(" ", text))
