"""The author's folder, the draft an agent works on, and moving an edit between them."""

from __future__ import annotations

import difflib
import os
import shutil
from difflib import SequenceMatcher
from pathlib import Path

from apps.write.models import BrowseEntry, BrowseResult
from protoneo.sdk import Conflict, ValidationFailed

_MANUSCRIPT_SUFFIXES = {".md", ".markdown", ".qmd", ".tex", ".bib", ".txt", ".rst", ".typ"}
_TEXT_SUFFIXES = _MANUSCRIPT_SUFFIXES | {".json", ".yaml", ".yml"}
_SKIP_DIRS = {"node_modules", "build", "dist", "__pycache__"}
_MAX_FILES = 2000
_MAX_BYTES = 32 * 1024 * 1024
_MAX_FILE_BYTES = 8 * 1024 * 1024


def allowed_roots() -> list[Path]:
    configured = os.environ.get("PROTONEO_WRITE_ROOTS")
    return (
        [Path(p).expanduser().resolve() for p in configured.split(os.pathsep) if p]
        if configured else [Path.home().resolve()]
    )


def browse(path: str | None) -> BrowseResult:
    roots = allowed_roots()
    if path is None:
        return BrowseResult(
            path=None, parent=None,
            directories=[BrowseEntry(name=str(root), path=str(root)) for root in roots],
            files=[],
        )
    chosen = Path(path).expanduser().resolve()
    if not chosen.is_dir() or not any(chosen.is_relative_to(root) for root in roots):
        raise ValidationFailed("browse path is outside the allowed Write roots")
    parent = (
        str(chosen.parent)
        if any(chosen.parent.is_relative_to(root) for root in roots) else None
    )
    directories: list[BrowseEntry] = []
    files: list[BrowseEntry] = []
    for child in sorted(chosen.iterdir(), key=lambda item: item.name.lower()):
        if child.name.startswith(".") or child.is_symlink():
            continue
        entry = BrowseEntry(name=child.name, path=str(child))
        if child.is_dir():
            directories.append(entry)
        elif child.is_file() and child.suffix.lower() in _MANUSCRIPT_SUFFIXES:
            files.append(entry)
        if len(directories) + len(files) >= 500:
            break
    return BrowseResult(
        path=str(chosen), parent=parent, directories=directories, files=files
    )


def validate_workspace(workspace_path: str, active_file: str) -> tuple[Path, Path]:
    cwd = Path(workspace_path).expanduser().resolve()
    if not cwd.is_dir():
        raise ValidationFailed(f"workspace is not a directory: {workspace_path}")
    if cwd == Path(cwd.anchor):
        raise ValidationFailed("filesystem root is too broad for a Write workspace")
    roots = allowed_roots()
    if not any(cwd.is_relative_to(root) for root in roots):
        raise ValidationFailed(
            "workspace is outside PROTONEO_WRITE_ROOTS "
            "(defaults to the current user's home directory)"
        )
    selected = cwd / active_file
    if selected.is_symlink():
        raise ValidationFailed("active_file must not be a symlink")
    target = selected.resolve()
    if not target.is_relative_to(cwd) or not target.is_file():
        raise ValidationFailed("active_file must be an existing file inside the workspace")
    if target.suffix.lower() == ".pdf":
        raise ValidationFailed("a PDF review needs an editable manuscript file to use Write")
    if target.suffix.lower() not in _MANUSCRIPT_SUFFIXES:
        raise ValidationFailed(
            "active_file must be a text manuscript "
            "(.md, .tex, .bib, .txt, .rst, .qmd, .typ)"
        )
    return cwd, target


def snapshot(cwd: Path) -> dict[str, str]:
    """The text files under ``cwd`` by relative path, within bounds a diff can hold."""
    files: dict[str, str] = {}
    total = 0
    for root, dirs, names in os.walk(cwd):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))
        for name in sorted(names):
            path = Path(root) / name
            if path.suffix.lower() not in _TEXT_SUFFIXES or path.is_symlink():
                continue
            if len(files) >= _MAX_FILES:
                raise ValidationFailed("workspace has too many manuscript files to snapshot")
            size = path.stat().st_size
            if size > _MAX_FILE_BYTES:
                raise ValidationFailed(f"{path.relative_to(cwd)} exceeds the 8 MB text file limit")
            total += size
            if total > _MAX_BYTES:
                raise ValidationFailed("workspace manuscript files exceed the 32 MB diff limit")
            content = path.read_bytes()
            if len(content) > _MAX_FILE_BYTES or b"\0" in content:
                raise ValidationFailed(f"{path.relative_to(cwd)} is too large or binary")
            try:
                files[str(path.relative_to(cwd))] = content.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValidationFailed(f"{path.relative_to(cwd)} is not UTF-8 text") from exc
    return files


Edits = dict[str, tuple[str | None, str | None]]
"""A changed file by relative path: its text before and after, None where it does not exist."""


def fill(draft: Path, files: dict[str, str]) -> None:
    """Make ``draft`` hold exactly ``files``, for its owner only."""
    shutil.rmtree(draft, ignore_errors=True)
    draft.mkdir(parents=True, mode=0o700)
    for name, text in files.items():
        path = draft / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")


def edits_between(before: dict[str, str], after: dict[str, str]) -> Edits:
    names = sorted(before.keys() | after.keys())
    return {n: (before.get(n), after.get(n)) for n in names if before.get(n) != after.get(n)}


def diff(edits: Edits) -> str:
    lines: list[str] = []
    for name, (old, new) in edits.items():
        lines += difflib.unified_diff(
            (old or "").splitlines(keepends=True), (new or "").splitlines(keepends=True),
            fromfile=f"a/{name}", tofile=f"b/{name}",
        )  # fmt: skip
    return "".join(lines)


def merge(old: str, new: str, now: str) -> str | None:
    """``now`` with the change from ``old`` to ``new``, or None when a line it touches, or one
    next to it, reads differently in ``now``."""
    if now == old:
        return new
    was, will, out = (text.splitlines(keepends=True) for text in (old, new, now))
    kept = SequenceMatcher(None, was, out, autojunk=False).get_matching_blocks()
    shift = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, was, will, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        first, last = max(0, i1 - 1), min(len(was), i2 + 1)
        block = next((m for m in kept if m.a <= first and last <= m.a + m.size), None)
        if block is None:
            return None
        at = block.b - block.a + i1 + shift
        out[at : at + i2 - i1] = will[j1:j2]
        shift += (j2 - j1) - (i2 - i1)
    return "".join(out)


def apply_edits(cwd: Path, edits: Edits, *, undo: bool = False) -> None:
    """Make the edits in ``cwd``, or take them back. All of them or, with a ``Conflict``, none."""
    ready: list[tuple[Path, str | None]] = []
    for name, (before, after) in edits.items():
        old, new = (after, before) if undo else (before, after)
        path = cwd / name
        if not path.resolve().is_relative_to(cwd):
            raise ValidationFailed(f"{name} leads out of the manuscript's folder")
        now = path.read_bytes().decode("utf-8") if path.is_file() else None
        if now == new:
            continue
        if now is None or old is None or new is None:
            if now != old:
                raise Conflict(_MOVED_ON.format(name))
            ready.append((path, new))
            continue
        merged = merge(old, new, now)
        if merged is None:
            raise Conflict(_MOVED_ON.format(name))
        ready.append((path, merged))
    for path, text in ready:
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        beside = path.with_name(f".{path.name}.new")
        beside.write_text(text, encoding="utf-8", newline="")
        if path.exists():
            shutil.copymode(path, beside)
        beside.replace(path)


_MOVED_ON = "{} has changed in the lines this edit touches, so nothing was changed. Ask again."
