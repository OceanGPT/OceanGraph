"""Resolve quoted text to a verbatim source span, ignoring capitalization only."""
from __future__ import annotations

import re


def source_quote(text: str, quote: str) -> str | None:
    if not quote:
        return None
    if quote in text:
        return quote
    match = re.search(re.escape(quote), text, re.IGNORECASE)
    return match.group() if match else None
