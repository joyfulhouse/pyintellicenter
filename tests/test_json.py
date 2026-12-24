"""The JSON helpers keep the strict behaviour the library had with orjson (#161)."""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any

import pytest

from pyintellicenter import _json
from pyintellicenter._json import JSONDecodeError, dumps, loads
from pyintellicenter.connection import ICProtocol

INVALID = {
    "NaN": b'{"a":NaN}',
    "infinity": b'{"a":-Infinity}',
    "float overflow": b'{"a":1e999}',
    "huge integer": b'{"a":' + b"9" * 5000 + b"}",
    "lone surrogate": b'{"a":"\\ud800"}',
    "lone surrogate, upper case": b'{"a":"\\uDC00"}',
    "lone surrogate in a key": b'{"\\ud800":1}',
    "invalid UTF-8": b'{"a":"\xff"}',
    "byte order mark": b"\xef\xbb\xbf{}",
    "UTF-16": '{"a":1}'.encode("utf-16-le"),
    "control character": b'{"a":"\x01"}',
    "very deep nesting": b"[" * 100_000 + b"]" * 100_000,
    "1025 nested arrays": b"[" * 1025 + b"]" * 1025,
    "1025 nested objects": b'{"a":' * 1025 + b"1" + b"}" * 1025,
    "trailing data": b"{} x",
    "truncated": b'{"a":',
    "empty": b"",
}


@pytest.mark.parametrize("data", INVALID.values(), ids=INVALID.keys())
def test_loads_rejects_with_one_exception_type(data: bytes):
    with pytest.raises(JSONDecodeError):
        loads(data)


@pytest.mark.parametrize("data", INVALID.values(), ids=INVALID.keys())
def test_invalid_frame_is_skipped_and_the_connection_survives(data: bytes):
    protocol = ICProtocol()
    seen: list[dict[str, Any]] = []
    protocol._dispatch_message = seen.append  # type: ignore[method-assign]
    protocol.data_received(data + b'\r\n{"command":"NotifyList"}\r\n')
    assert seen == [{"command": "NotifyList"}]


def test_loads_accepts_every_input_type_and_keeps_python_types():
    text = '{"s":"\\ud83d\\ude00é","i":1,"f":1.5,"b":true,"n":null,"l":[],"z":-0.0}'
    expected = {"s": "\U0001f600é", "i": 1, "f": 1.5, "b": True, "n": None, "l": [], "z": 0.0}
    for data in (text, text.encode(), bytearray(text.encode())):
        value = loads(data)
        assert value == expected
        assert [type(v) for v in value.values()] == [type(v) for v in expected.values()]
    assert loads(rb'"C:\\udder"') == "C:\\udder"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("9223372036854775808", int),
        ("18446744073709551615", int),
        ("18446744073709551616", float),
        ("-9223372036854775808", int),
        ("-9223372036854775809", float),
    ],
)
def test_integers_beyond_64_bits_become_floats(text: str, kind: type):
    value = loads(text)
    assert type(value) is kind
    assert value == kind(text)


def test_nesting_limit_is_the_same_on_every_platform():
    assert loads(b"[" * 1024 + b"]" * 1024)
    assert loads(b'{"a":' * 1024 + b"1" + b"}" * 1024)
    # Many shallow containers are fine, and so are brackets inside strings.
    assert len(loads(b"[" + b"[{}]," * 2000 + b"[]]")) == 2001
    assert loads(b'["' + b"[{" * 2000 + b'"]') == ["[{" * 2000]
    deepest = b"[" * 1023 + b"]" * 1023
    assert len(loads(b"[[]," + deepest + b"," + deepest + b"]")) == 3
    with pytest.raises(JSONDecodeError):
        loads(b'{"a":' + b"[" * 1024 + b"]" * 1024 + b',"a":1}')
    with pytest.raises(JSONDecodeError):  # brackets in strings do not count
        loads(b'["]\\"]",' * 1025 + b"1" + b"]" * 1025)


def test_deep_nesting_never_reaches_the_parser(monkeypatch: pytest.MonkeyPatch):
    # Python 3.13 can crash there if the thread's stack is small.
    monkeypatch.setattr(_json, "_decode", lambda _: pytest.fail("parsed"))
    for data in (INVALID["very deep nesting"], b"[" * 100_000, b'{"a":[' * 50_000):
        with pytest.raises(JSONDecodeError, match="nesting too deep"):
            loads(data)


def test_dumps_is_compact_utf8():
    value = {"b": ["é", 1, 1.5, None, True], "a": (1,)}
    assert dumps(value) == '{"b":["é",1,1.5,null,true],"a":[1]}'.encode()
    assert dumps(value, sort_keys=True).startswith(b'{"a"')


def test_dumps_rejects_with_type_error():
    loop: list[Any] = []
    loop.append(loop)
    for value in ("\ud800", float("nan"), float("inf"), {1}, b"x", loop, datetime.date.min):
        with pytest.raises(TypeError):
            dumps(value)


def test_orjson_is_not_a_dependency():
    root = Path(__file__).resolve().parent.parent
    assert "orjson" not in (root / "pyproject.toml").read_text()
    pattern = re.compile(r"^\s*(?:import|from)\s+orjson", re.MULTILINE)
    offenders = [p.name for p in (root / "src").rglob("*.py") if pattern.search(p.read_text())]
    assert offenders == []


def test_errors_do_not_quote_the_payload():
    with pytest.raises(JSONDecodeError) as err:
        loads(json.dumps({"PASSWRD": "8642"})[:-1])
    assert "8642" not in str(err.value)
