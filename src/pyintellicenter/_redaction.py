"""Credential masking for human-readable model representations."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

# Case-insensitive credential key names handled by library diagnostics.
CREDENTIAL_KEYS = frozenset({"passwrd", "password", "passcode"})


def _is_credential_key(key: Any) -> bool:
    return isinstance(key, str) and key.casefold() in CREDENTIAL_KEYS


def _redact_credentials(value: Any) -> Any:
    """Return a diagnostic copy; raw model values remain available to callers."""
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _is_credential_key(key) else _redact_credentials(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_credentials(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_credentials(item) for item in value)
    return value


def _drop_credentials(value: Any) -> Any:
    """Return a detached copy with credential keys removed at every depth.

    Unlike :func:`_redact_credentials`, the key itself is omitted, so neither
    the value nor its presence survives in the copy.
    """
    if isinstance(value, Mapping):
        return {
            key: _drop_credentials(item)
            for key, item in value.items()
            if not _is_credential_key(key)
        }
    if isinstance(value, list):
        return [_drop_credentials(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_drop_credentials(item) for item in value)
    return deepcopy(value)
