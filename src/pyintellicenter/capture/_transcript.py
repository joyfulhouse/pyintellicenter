"""JSON Lines transcript format: one header line, then one record per line."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from .._json import JSONDecodeError, dumps, loads
from ._redact import Redactor, find_user_objnams, scan_for_leaks

FORMAT = "pyintellicenter-capture"
VERSION = 1


class TranscriptError(ValueError):
    """The file is not a readable capture transcript."""


def utc_now() -> str:
    """Return the current UTC time as an ISO 8601 string with a Z suffix."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(slots=True)
class Transcript:
    """A loaded transcript. ``records`` exclude the header line."""

    header: dict[str, Any]
    records: list[dict[str, Any]]
    sha256: str = ""
    path: Path | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _record_problem(record: Any) -> str | None:
    """Return why ``record`` cannot be used, or None."""
    if not isinstance(record, dict):
        return "record must be a JSON object"
    kind = record.get("type")
    if not isinstance(kind, str):
        return "type must be a string"
    if kind == "request" and not _is_int(record.get("seq")):
        return "a request needs an integer seq"
    if record.get("request_seq") is not None and not _is_int(record["request_seq"]):
        return "request_seq must be an integer"
    if kind in {"response", "notification"} and not isinstance(record.get("payload"), dict | None):
        return "payload must be a JSON object"
    if kind == "event":
        if not isinstance(record.get("event"), str | None):
            return "event must be a string"
        if not isinstance(record.get("detail"), dict | None):
            return "detail must be a JSON object"
    return None


def load_transcript(path: str | Path) -> Transcript:
    """Load and validate a transcript written by ``record``."""
    path = Path(path)
    data = path.read_bytes()
    parsed: list[tuple[int, Any]] = []
    for number, line in enumerate(data.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            parsed.append((number, loads(line)))
        except JSONDecodeError as err:
            raise TranscriptError(f"{path}: line {number}: invalid JSON: {err.msg}") from err
    if not parsed:
        raise TranscriptError(f"{path}: empty transcript")
    header = parsed[0][1]
    if not isinstance(header, dict) or header.get("type") != "header":
        raise TranscriptError(f"{path}: first line is not a transcript header")
    if header.get("format") != FORMAT:
        raise TranscriptError(f"{path}: not a {FORMAT} transcript")
    if header.get("version") != VERSION:
        raise TranscriptError(
            f"{path}: transcript version {header.get('version')!r} is not supported "
            f"(this library reads version {VERSION})"
        )
    issues = header.get("issues", [])
    if not isinstance(issues, list) or not all(_is_int(i) for i in issues):
        raise TranscriptError(f"{path}: header issues must be a list of integers")
    records = []
    for number, record in parsed[1:]:
        if (problem := _record_problem(record)) is not None:
            raise TranscriptError(f"{path}: line {number}: {problem}")
        records.append(record)
    return Transcript(header, records, hashlib.sha256(data).hexdigest(), path)


def find_unredacted(transcript: Transcript) -> list[str]:
    """Return findings for values that look like credentials or personal data.

    This is a safety net, not a guarantee: review a transcript before sharing.
    """
    findings: list[str] = []
    user_objnams = find_user_objnams(transcript.records)
    for index, record in enumerate([transcript.header, *transcript.records]):
        findings.extend(
            f"line {index + 1}: {f}" for f in scan_for_leaks(record, user_objnams=user_objnams)
        )
    return findings


class TranscriptWriter:
    """Append redacted, timestamped, sequenced records; flushes every line."""

    def __init__(self, stream: IO[bytes], redactor: Redactor) -> None:
        self._stream = stream
        self._redactor = redactor
        self._seq = 0
        self._start = time.monotonic()

    @property
    def elapsed(self) -> float:
        """Seconds since the writer was created (monotonic)."""
        return time.monotonic() - self._start

    def header(self, header: dict[str, Any]) -> None:
        """Write the header line."""
        self._emit({"type": "header", "format": FORMAT, "version": VERSION, **header})

    def write(self, record_type: str, **fields: Any) -> int:
        """Write one record and return its sequence number."""
        self._seq += 1
        record = {
            "seq": self._seq,
            "t": round(self.elapsed, 4),
            "utc": utc_now(),
            "type": record_type,
            **fields,
        }
        self._emit(record)
        return self._seq

    def _emit(self, record: dict[str, Any]) -> None:
        redacted = self._redactor.redact(record)
        self._stream.write(dumps(redacted) + b"\n")
        self._stream.flush()
