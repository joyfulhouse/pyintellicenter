"""JSON Lines transcript format: one header line, then one record per line."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import orjson

from ._redact import Redactor, scan_for_leaks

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


def load_transcript(path: str | Path) -> Transcript:
    """Load and validate a transcript written by ``record``."""
    path = Path(path)
    data = path.read_bytes()
    lines = [line for line in data.splitlines() if line.strip()]
    if not lines:
        raise TranscriptError(f"{path}: empty transcript")
    try:
        parsed = [orjson.loads(line) for line in lines]
    except orjson.JSONDecodeError as err:
        raise TranscriptError(f"{path}: invalid JSON line: {err}") from err
    header = parsed[0]
    if not isinstance(header, dict) or header.get("type") != "header":
        raise TranscriptError(f"{path}: first line is not a transcript header")
    if header.get("format") != FORMAT:
        raise TranscriptError(f"{path}: not a {FORMAT} transcript")
    if header.get("version") != VERSION:
        raise TranscriptError(
            f"{path}: transcript version {header.get('version')!r} is not supported "
            f"(this library reads version {VERSION})"
        )
    records = parsed[1:]
    if not all(isinstance(r, dict) for r in records):
        raise TranscriptError(f"{path}: every record must be a JSON object")
    return Transcript(header, records, hashlib.sha256(data).hexdigest(), path)


def find_unredacted(transcript: Transcript) -> list[str]:
    """Return findings for values that look like credentials or personal data.

    This is a safety net, not a guarantee: review a transcript before sharing.
    """
    findings: list[str] = []
    for index, record in enumerate([transcript.header, *transcript.records]):
        findings.extend(f"line {index + 1}: {f}" for f in scan_for_leaks(record))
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
        self._stream.write(orjson.dumps(redacted) + b"\n")
        self._stream.flush()
