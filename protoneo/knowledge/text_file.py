"""Reading text files in unknown encodings."""

from pathlib import Path

from charset_normalizer import from_bytes


def read_text(path: str | Path) -> str:
    """The file's text, read as UTF-8 or else in the encoding its bytes suggest."""
    data = Path(path).read_bytes()
    try:
        return data.decode()
    except UnicodeDecodeError:
        guess = from_bytes(data).best()
        return str(guess) if guess else data.decode(errors="replace")
