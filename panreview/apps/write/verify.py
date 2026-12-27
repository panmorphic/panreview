"""Read the manuscript as an edit would leave it and launch a linked Review job."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from panreview.apps.review.jobs import LaunchRequest, launch
from panreview.apps.write.models import Verification
from panreview.apps.write.store import WriteStore
from panreview.apps.write.workspace import validate_workspace
from panreview.sdk import Conflict, KernelContext, ValidationFailed

_SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "build", "dist", "__pycache__"})
_LATEX_SUFFIXES = frozenset(
    {
        ".tex",
        ".ltx",
        ".latex",
        ".bib",
        ".bbl",
        ".sty",
        ".cls",
        ".bst",
        ".clo",
        ".def",
        ".cfg",
        ".bbx",
        ".cbx",
        ".lbx",
        ".tikz",
        ".pgf",
        ".txt",
        ".md",
        ".csv",
        ".dat",
        ".tsv",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".pdf",
        ".eps",
        ".ps",
        ".svg",
        ".tif",
        ".tiff",
        ".bmp",
    }
)
_MAX_ARCHIVE_FILES = 500
_MAX_ARCHIVE_BYTES = 128 * 1024 * 1024


def _archive_latex_project(
    workspace: Path, active: str, destination: Path, edited: dict[str, str | None]
) -> None:
    """The project's files with ``edited`` text in place of what the workspace holds."""
    members: dict[str, Path] = {}
    total_bytes = 0
    for root, dirs, names in os.walk(workspace):
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in _SKIP_DIRS
            and not name.startswith(".")
            and not (Path(root) / name).is_symlink()
        )
        for name in sorted(names):
            path = Path(root) / name
            if (
                name.startswith(".")
                or path.is_symlink()
                or path.suffix.lower() not in _LATEX_SUFFIXES
            ):
                continue
            total_bytes += path.stat().st_size
            members[path.relative_to(workspace).as_posix()] = path
            if len(members) > _MAX_ARCHIVE_FILES or total_bytes > _MAX_ARCHIVE_BYTES:
                raise ValidationFailed("LaTeX project exceeds the verification archive limit")
    if active not in members:
        raise ValidationFailed("selected LaTeX manuscript is not in the verification archive")
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name, path in members.items():
            if name not in edited:
                archive.write(path, name)
        for name, text in edited.items():
            if text is not None:
                archive.writestr(name, text)


async def verify(ctx: KernelContext, turn_id: str, program_id: str = "self_check") -> Verification:
    if "review" not in ctx.apps:
        raise Conflict("the Review app is needed to check an edit")
    if program_id not in ("self_check", "advisor_feedback"):
        raise ValidationFailed("verification program must be self_check or advisor_feedback")
    store = WriteStore(ctx)
    turn = await store.turn(turn_id)
    if turn.status != "completed":
        raise Conflict("only a completed Write turn can be verified")
    session = await store.session(turn.session_id)
    modified_manuscript = session.active_file in turn.changed_files or (
        Path(session.active_file).suffix.lower() == ".tex"
        and any(Path(path).suffix.lower() == ".tex" for path in turn.changed_files)
    )
    if not modified_manuscript:
        raise Conflict("the Write turn did not change the selected manuscript")
    if any(item.turn_id == turn_id for item in await store.verifications(turn.session_id)):
        raise Conflict("this Write turn already has a verification review")
    workspace, target = validate_workspace(session.workspace_path, session.active_file)
    # The edit as proposed, kept or not: a check can come before the verdict.
    edited = {name: new for name, (_, new) in (await store.edits(turn_id)).items()}
    with TemporaryDirectory(prefix="verify-", dir=ctx.home) as temp:
        if target.suffix.lower() == ".tex":
            copy = Path(temp) / "manuscript.zip"
            _archive_latex_project(workspace, session.active_file, copy, edited)
        else:
            copy = Path(temp) / target.name
            copy.write_text(edited[session.active_file] or "", encoding="utf-8", newline="")
        source = await ctx.sources.ingest_file(copy)
    if source.status != "ready":
        raise Conflict(f"edited manuscript could not be ingested: {source.error or source.status}")
    job = await launch(
        ctx,
        LaunchRequest(
            source_ids=[source.source_id],
            program_id=program_id,
            role="author",
            title=f"Revision verification: {target.name}",
        ),
    )
    return await store.add_verification(
        session.session_id, turn_id, source.source_id, job.job_id, job.run_id
    )
