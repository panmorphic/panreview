"""Keeping credentials out of error messages."""

from __future__ import annotations

import re

_SENSITIVE_ERROR_PATTERNS = (
    (re.compile(r'("user_id"\s*:\s*)"[^"]+"'), r'\1"[redacted]"'),
    (re.compile(r'("api_key"\s*:\s*)"[^"]+"', re.IGNORECASE), r'\1"[redacted]"'),
    (re.compile(r'("access_token"\s*:\s*)"[^"]+"', re.IGNORECASE), r'\1"[redacted]"'),
    (re.compile(r'("refresh_token"\s*:\s*)"[^"]+"', re.IGNORECASE), r'\1"[redacted]"'),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), r"\1[redacted]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{12,})\b"), "[redacted]"),
)


def sanitize_error_message(error: object) -> str:
    """Strip provider/account identifiers from UI-facing errors."""
    message = str(error)
    for pattern, replacement in _SENSITIVE_ERROR_PATTERNS:
        message = pattern.sub(replacement, message)
    return message
