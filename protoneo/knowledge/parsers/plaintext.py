"""Plain text parser."""

from pathlib import Path

from ..text_file import read_text
from ..types import ParseResult


class PlainTextParser:
    """Reads plain text files."""

    @property
    def name(self) -> str:
        return "plaintext"

    @property
    def supported_extensions(self) -> set[str]:
        return {".txt", ".text"}

    def available(self) -> bool:
        return True

    async def parse(self, path: Path, options: dict | None = None) -> ParseResult:
        text = read_text(path)
        return ParseResult(text=text)
