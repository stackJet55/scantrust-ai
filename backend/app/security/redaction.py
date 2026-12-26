"""Mask values that may be secret before anything reaches a user, a report or a log."""

import re
import traceback
from pathlib import Path
from urllib.parse import unquote

APP = str(Path(__file__).parents[1])
MASK = "***"
_SENSITIVE_NAMES = {
    "token", "reset", "key", "apikey", "auth", "session", "password", "verify", "invite",
    "magic", "secret", "code", "otp", "confirm", "activate", "unsubscribe", "login-link",
}  # fmt: skip


def describe_error(error: BaseException) -> str:
    """The type, and the last line of this application it passed through. For logs.

    The text of an error can quote an address, a password or what a provider sent.
    """
    own = [f for f in traceback.extract_tb(error.__traceback__) if f.filename.startswith(APP)]
    place = f"@{Path(own[-1].filename).name}:{own[-1].lineno}" if own else ""
    return type(error).__name__ + place


def looks_secret(text: str) -> bool:
    """Heuristic: email addresses, long opaque strings and long numbers."""
    decoded = unquote(text)
    if "@" in decoded or len(decoded) >= 32 or re.search(r"\d{7,}", decoded):
        return True
    has_digit = any(c.isdigit() for c in decoded)
    has_alpha = any(c.isalpha() for c in decoded)
    return len(decoded) >= 12 and has_digit and has_alpha and "-" not in decoded


def mask_name(name: str) -> str:
    return MASK if looks_secret(name) else name


def mask_path(path: str) -> str:
    masked, previous = [], ""
    for segment in path.split("/"):
        hide = bool(segment) and (previous.lower() in _SENSITIVE_NAMES or looks_secret(segment))
        masked.append(MASK if hide else segment)
        previous = segment
    return "/".join(masked)


def mask_query(query: str) -> str:
    """Keep parameter names and hide every value."""
    parts = []
    for pair in query.split("&"):
        name, equals, value = pair.partition("=")
        parts.append(mask_name(name) + (equals + MASK if value else equals))
    return "&".join(parts)
