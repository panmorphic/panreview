"""The author's folder: what may be opened, and how an edit is moved into changed text."""

from __future__ import annotations

from pathlib import Path

import pytest

from panreview.apps.write.workspace import apply_edits, browse, merge, snapshot, validate_workspace
from panreview.sdk import Conflict, ValidationFailed


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PANREVIEW_WRITE_ROOTS", str(tmp_path))
    made = tmp_path / "paper"
    made.mkdir()
    (made / "paper.md").write_text("Draft.\n")
    return made


@pytest.mark.parametrize("selected", ["../outside.md", "link.md", "nested/paper.md"])
def test_active_file_cannot_escape_workspace(folder: Path, selected: str) -> None:
    (folder.parent / "outside.md").write_text("private")
    (folder / "link.md").symlink_to(folder.parent / "outside.md")
    (folder / "nested").symlink_to(folder.parent)
    with pytest.raises(ValidationFailed):
        validate_workspace(str(folder), selected)
    with pytest.raises(ValidationFailed):
        browse(str(folder.parent.parent))


def test_a_pdf_is_not_an_editable_manuscript(folder: Path) -> None:
    (folder / "paper.md").rename(folder / "paper.pdf")
    with pytest.raises(ValidationFailed, match="editable manuscript"):
        validate_workspace(str(folder), "paper.pdf")
    assert browse(str(folder)).files == []


@pytest.mark.parametrize("content", [b"\0binary", b"x" * (8 * 1024 * 1024 + 1)])
def test_snapshot_rejects_binary_and_huge_text(folder: Path, content: bytes) -> None:
    (folder / "paper.md").write_bytes(content)
    with pytest.raises(ValidationFailed):
        snapshot(folder)


OLD = "a\nb\nc\nd\ne\nf\ng\n"


@pytest.mark.parametrize(
    ("new", "now", "merged"),
    [
        ("a\nb\nC\nd\ne\nf\ng\n", OLD, "a\nb\nC\nd\ne\nf\ng\n"),
        ("a\nb\nC\nd\ne\nF1\nF2\ng\n", "top\na\nb\nc\nd\nmid\ne\nf\ng\n",
         "top\na\nb\nC\nd\nmid\ne\nF1\nF2\ng\n"),
        ("a\nb\nc\nd\ne\nf\ng\nh\n", "A\nb\nc\nd\ne\nf\ng\n", "A\nb\nc\nd\ne\nf\ng\nh\n"),
        ("a\nb\nC\nd\ne\nf\ng\n", "a\nb\nmine\nd\ne\nf\ng\n", None),
        ("a\nb\nC\nd\ne\nf\ng\n", "a\nmine\nc\nd\ne\nf\ng\n", None),
    ],
)  # fmt: skip
def test_an_edit_moves_into_text_that_changed_elsewhere(
    new: str, now: str, merged: str | None
) -> None:
    assert merge(OLD, new, now) == merged


def test_edits_across_files_are_all_or_nothing(folder: Path) -> None:
    (folder / "refs.bib").write_text("@a{}\r\n", newline="")
    edits = {
        "new/part.md": (None, "Part.\n"), "refs.bib": ("@a{}\r\n", "@a{}\r\n@b{}\r\n"),
        "paper.md": ("Draft.\n", "Better.\n"),
    }  # fmt: skip
    apply_edits(folder, edits)
    assert (folder / "new" / "part.md").read_text() == "Part.\n"
    assert (folder / "refs.bib").read_bytes() == b"@a{}\r\n@b{}\r\n"
    (folder / "paper.md").write_text("Rewritten by hand.\n")
    with pytest.raises(Conflict, match="paper.md has changed"):
        apply_edits(folder, edits, undo=True)
    assert (folder / "new" / "part.md").exists()
    (folder / "paper.md").write_text("Better.\n")
    apply_edits(folder, edits, undo=True)
    assert not (folder / "new" / "part.md").exists()
    assert snapshot(folder) == {"paper.md": "Draft.\n", "refs.bib": "@a{}\r\n"}
