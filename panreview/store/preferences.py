"""What Settings keeps: model servers, extra agents, how documents are read, literature lookup.

One JSON file, ``<home>/settings.json``, readable by its owner only because a
server's API key can live in it. Every change is validated as a whole and
replaces the file in one step.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from panreview.core.errors import ValidationFailed

__all__ = [
    "AgentCommand", "Connection", "DocumentReading", "Literature", "Preferences",
    "PreferencesFile", "RESERVED_IDS", "slug",
]  # fmt: skip

RESERVED_IDS = frozenset({"claude", "codex", "copilot", "antigravity", "environment", "cloud"})
"""Route prefixes the kernel gives out itself, so no server or agent of the user's takes one."""
_ID = r"^[a-z0-9][a-z0-9-]{0,39}$"


def slug(text: str) -> str:
    """``text`` as an id: ``LM Studio`` becomes ``lm-studio``."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "server"


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _Named(_Strict):
    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True

    @field_validator("id")
    @classmethod
    def _free(cls, value: str) -> str:
        if value in RESERVED_IDS:
            raise ValueError(f"{value!r} is a built-in name; choose another id")
        return value


class Connection(_Named):
    """An OpenAI-compatible model server. Its models are the routes ``<id>/<model>``."""

    url: str
    api_key: str = ""
    api_key_env: str = Field(default="", pattern=r"^([A-Za-z_][A-Za-z0-9_]*)?$")
    """An environment variable that holds the key; it wins over a stored key."""

    @field_validator("url")
    @classmethod
    def _http(cls, value: str) -> str:
        parsed = urlsplit(value.strip().rstrip("/"))
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("the address must start with http:// or https://")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("the address must not hold credentials, a query or a fragment")
        return parsed.geturl()

    def key(self) -> str | None:
        return os.environ.get(self.api_key_env) or self.api_key or None


class AgentCommand(_Named):
    """Another coding agent that speaks ACP over stdio. Its models are ``<id>/<model>``."""

    command: list[str] = Field(min_length=1, max_length=32)
    env: dict[str, str] = {}
    """Set for the agent only; ``$NAME`` as the whole value reads this process's variable."""
    locality: Literal["local", "lan", "cloud"] = "cloud"
    """Where its models run. Text goes to a ``cloud`` agent only after the user is told so."""


class DocumentReading(_Strict):
    ocr: bool = False
    """Read the text of scanned pages."""
    formulas: bool = False
    """Turn equations into LaTeX."""

    def docling(self) -> dict[str, bool] | None:
        """The Docling options that differ from the default, or None when none do. None keeps
        the parse identity of a source read with the defaults."""
        chosen = {"do_ocr": self.ocr, "do_formula_enrichment": self.formulas}
        return {k: v for k, v in chosen.items() if v} or None


class Literature(_Strict):
    """Looking up related work outside the machine. Off until the user turns it on."""

    enabled: bool = False


class Preferences(_Strict):
    connections: list[Connection] = []
    agents: list[AgentCommand] = []
    documents: DocumentReading = DocumentReading()
    literature: Literature = Literature()

    @model_validator(mode="after")
    def _unique(self) -> Preferences:
        ids = [entry.id for entry in (*self.connections, *self.agents)]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise ValueError(f"used more than once: {', '.join(twice)}")
        return self


class PreferencesFile:
    """The file, read once and kept. A file that does not validate is an error, never a reset."""

    def __init__(self, home: Path) -> None:
        self.path = home / "settings.json"
        self._value: Preferences | None = None

    def get(self) -> Preferences:
        if self._value is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raw = {}
            except (OSError, ValueError) as exc:
                raise ValidationFailed(f"cannot read {self.path}: {exc}") from exc
            self._value = self._valid(raw)
        return self._value

    def change(self, edit: Callable[[Preferences], Preferences]) -> Preferences:
        """Apply ``edit``, validate the result as a whole and write it."""
        value = self._valid(edit(self.get()).model_dump())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix=".settings-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(value.model_dump_json(indent=2) + "\n")
            os.replace(name, self.path)  # mkstemp made it 0600
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        self._value = value
        return value

    def _valid(self, raw: object) -> Preferences:
        try:
            return Preferences.model_validate(raw)
        except ValidationError as exc:
            errors = [
                f"{'.'.join(map(str, e['loc'])) or 'settings'}: {e['msg']}" for e in exc.errors()
            ]
            raise ValidationFailed("the settings are not valid", errors=errors) from exc
