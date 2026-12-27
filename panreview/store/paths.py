"""Filesystem locations for the local store.

``PANREVIEW_HOME`` defaults to the platform's data directory. The database lives at
``$PANREVIEW_HOME/data/panreview.db`` unless ``PANREVIEW_DB`` names another file.
Large artifacts live beside the database in ``artifacts/<h[0:2]>/<h>``.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

__all__ = ["artifact_dir_for", "artifact_path", "db_path", "panreview_home"]


def panreview_home(env: Mapping[str, str] | None = None) -> Path:
    """The PanReview home directory."""
    source = os.environ if env is None else env
    raw = source.get("PANREVIEW_HOME")
    if raw:
        return Path(raw).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(source.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(source.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    return (base / "panreview").expanduser().resolve()


def db_path(env: Mapping[str, str] | None = None) -> Path:
    """The database file, honoring ``PANREVIEW_DB``."""
    source = os.environ if env is None else env
    raw = source.get("PANREVIEW_DB")
    if raw:
        return Path(raw).expanduser().resolve()
    return panreview_home(source) / "data" / "panreview.db"


def artifact_dir_for(database: Path) -> Path:
    """The artifact root that belongs to ``database`` (a sibling ``artifacts`` dir)."""
    return database.parent / "artifacts"


def artifact_path(root: Path, artifact_id: str) -> Path:
    """Content-addressed location of an artifact under ``root``."""
    return root / artifact_id[:2] / artifact_id
