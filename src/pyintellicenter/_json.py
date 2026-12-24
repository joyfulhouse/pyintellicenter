"""Strict JSON for panel frames and transcripts, on the standard library.

``json`` accepts input that is not valid JSON or not valid Unicode, and reports
problems with several exception types. These helpers accept only strict UTF-8
JSON and raise one exception type each way: :class:`json.JSONDecodeError` from
:func:`loads` and :class:`TypeError` from :func:`dumps`.
"""

from __future__ import annotations

import json
import math
import re
from json import JSONDecodeError
from typing import Any, NoReturn

__all__ = ["JSONDecodeError", "dumps", "loads"]

_MIN_INT = -(2**63)
_MAX_INT = 2**64 - 1
_MAX_DEPTH = 1024
# Strings (also an unfinished one) and everything else that is not a bracket.
# Possessive, so that it stays linear on any input.
_NOT_BRACKETS = re.compile(r'"(?:[^"\\]++|\\.)*+"?|[^"\[\]{}]++', re.DOTALL)


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not valid JSON")


def _parse_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("number out of range")
    return value


def _parse_int(text: str) -> int | float:
    """Return an int, or a float when the number does not fit in 64 bits."""
    if len(text) < 19:
        return int(text)
    if len(text) <= 20 and _MIN_INT <= (value := int(text)) <= _MAX_INT:
        return value
    return _parse_float(text)


def _check_depth(text: str) -> None:
    """Reject deep nesting before it is parsed.

    How deep ``json`` itself goes depends on the platform, and Python 3.13 can
    overflow a small thread stack.
    """
    if text.count("[") + text.count("{") <= _MAX_DEPTH:
        return
    depth = 0
    for bracket in _NOT_BRACKETS.sub("", text):
        depth += 1 if bracket in "[{" else -1
        if depth > _MAX_DEPTH:
            raise ValueError("nesting too deep")


_decode = json.JSONDecoder(
    parse_constant=_reject_constant, parse_float=_parse_float, parse_int=_parse_int
).decode
_encode = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode
_encode_sorted = json.JSONEncoder(
    ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
).encode


def loads(data: str | bytes | bytearray) -> Any:
    """Decode one strict JSON document, or raise :class:`JSONDecodeError`."""
    try:
        text = data if isinstance(data, str) else data.decode("utf-8")
        _check_depth(text)
        value = _decode(text)
        if "\\ud" in text or "\\uD" in text:
            # An escaped surrogate without its pair cannot be encoded again.
            _encode(value).encode("utf-8")
    except JSONDecodeError:
        raise
    except UnicodeError as err:
        raise JSONDecodeError("invalid Unicode", "", 0) from err
    except RecursionError as err:
        raise JSONDecodeError("nesting too deep", "", 0) from err
    except ValueError as err:
        raise JSONDecodeError(str(err), "", 0) from err
    return value


def dumps(value: Any, *, sort_keys: bool = False) -> bytes:
    """Encode ``value`` as compact UTF-8 JSON, or raise :class:`TypeError`."""
    try:
        return (_encode_sorted if sort_keys else _encode)(value).encode("utf-8")
    except (ValueError, RecursionError) as err:
        raise TypeError(f"value is not JSON serializable: {type(err).__name__}") from err
