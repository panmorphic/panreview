"""Splits long text into overlapping pieces that fit a model's context."""

import re

from ..agents.types import Document

_BREAK = re.compile(r"\n{2,}|[.!?]\s")


def chunk_text(text: str, size: int = 2000, overlap: int = 200) -> list[str]:
    """Pieces of at most ``size`` characters, each starting ``overlap`` before the last one's end.

    A piece ends at the last paragraph or sentence break in its final two thirds,
    or at ``size`` when there is none.
    """
    pieces = []
    start = 0
    while len(text) - start > size:
        limit = start + size
        breaks = [match.end() for match in _BREAK.finditer(text, start + size // 3, limit)]
        end = breaks[-1] if breaks else limit
        pieces.append(text[start:end])
        start = end - overlap
    pieces.append(text[start:])
    return [piece.strip() for piece in pieces if piece.strip()]


def chunk_document(doc: Document) -> Document:
    """Fill ``doc.chunks`` from its text."""
    doc.chunks = chunk_text(doc.text)
    return doc
