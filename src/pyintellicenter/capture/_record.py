"""Record a redacted, read-only capture from a panel."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Literal

from ..connection import ICConnection
from ..discovery import ICUnit, discover_intellicenter_units
from ..exceptions import ICConnectionError, ICError, ICResponseError, ICTimeoutError
from ._guard import check_read_only
from ._probes import ISSUES, Probe, build_requests, select_probes
from ._redact import Redactor
from ._transcript import TranscriptWriter, load_transcript, utc_now

if TYPE_CHECKING:
    from collections.abc import Sequence

TRANSCRIPT_NAME = "transcript.jsonl"


class CaptureSetupError(ICError):
    """The capture could not start (for example, ambiguous discovery)."""


def default_out_dir() -> Path:
    """Return ``./intellicenter-capture-<UTC timestamp>``."""
    return Path(f"intellicenter-capture-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}")


@dataclass(frozen=True, slots=True)
class CaptureOptions:
    """Inputs for :func:`run_capture`. Nothing here enables a write."""

    host: str | None = None
    port: int | None = None
    transport: Literal["tcp", "websocket"] = "tcp"
    issues: tuple[int, ...] | None = None
    duration: float = 120.0
    out_dir: Path = field(default_factory=default_out_dir)
    experimental: bool = False
    history_start: str | None = None
    history_end: str | None = None
    reconnect: bool = True
    reconnect_delay: float = 5.0
    request_timeout: float = 15.0
    discover: bool = False
    discovery_timeout: float = 10.0
    pseudonymize_names: bool = False


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Paths written by :func:`run_capture`."""

    transcript_path: Path
    checklist_paths: tuple[Path, ...]
    connected: bool
    interrupted: bool = False


def _object_names(response: dict[str, Any]) -> list[str]:
    rows = response.get("objectList")
    if not isinstance(rows, list):
        return []
    return [r["objnam"] for r in rows if isinstance(r, dict) and isinstance(r.get("objnam"), str)]


class _Session:
    """One capture run: a connection generation plus the transcript."""

    def __init__(self, options: CaptureOptions, writer: TranscriptWriter, host: str) -> None:
        self.options = options
        self.writer = writer
        self.host = host
        self.probes = select_probes(options.issues, experimental=options.experimental)
        self.conn: ICConnection | None = None
        self.lost = asyncio.Event()
        self.ever_connected = False
        self.probes_done = False

    def _on_notification(self, _sequence: int, message: dict[str, Any]) -> None:
        self.writer.write("notification", payload=message)

    def _on_disconnect(self, exc: Exception | None) -> None:
        self.writer.write(
            "event", event="disconnected", detail={"reason": repr(exc) if exc else None}
        )
        self.lost.set()

    async def connect(self, phase: str) -> bool:
        conn = ICConnection(
            self.host,
            self.options.port,
            response_timeout=self.options.request_timeout,
            transport=self.options.transport,
        )
        # Observers run as each frame arrives. The callback queue is bounded and
        # merges frames in a burst, which would lose evidence.
        conn.add_notification_observer(self._on_notification)
        try:
            await conn.connect()
        except (ICError, OSError) as err:
            self.writer.write(
                "event", event="connect_failed", detail={"phase": phase, "error": repr(err)}
            )
            await conn.disconnect()
            return False
        conn.set_disconnect_callback(self._on_disconnect)
        self.conn = conn
        self.lost = asyncio.Event()
        self.ever_connected = True
        return True

    async def run_probes(self, phase: str, probes: Sequence[Probe]) -> bool:
        """Send ``probes`` in order; return False if the connection was lost."""
        objects: dict[str, list[str]] = {}
        for probe in probes:
            requests = build_requests(probe, self.options, objects)
            if not requests:
                reason = (
                    "needs --history-start and --history-end"
                    if probe.needs_history_times
                    else f"no objects returned by {probe.subscribe_from}"
                )
                self.writer.write("probe_skipped", probe=probe.id, phase=phase, reason=reason)
                continue
            for command, fields in requests:
                check_read_only(command, fields)  # raises before anything is sent
                if self.conn is None or not self.conn.connected:
                    self.writer.write(
                        "error", probe=probe.id, phase=phase, command=command, kind="not_connected"
                    )
                    return False
                seq = self.writer.write(
                    "request", probe=probe.id, phase=phase, command=command, payload=fields
                )
                try:
                    response = await self.conn.send_request(command, **fields)
                except ICResponseError as err:
                    self.writer.write(
                        "error",
                        probe=probe.id,
                        phase=phase,
                        command=command,
                        request_seq=seq,
                        kind="response",
                        code=err.code,
                    )
                except ICTimeoutError as err:
                    self.writer.write(
                        "error",
                        probe=probe.id,
                        phase=phase,
                        command=command,
                        request_seq=seq,
                        kind="timeout",
                        delivery_uncertain=err.delivery_uncertain,
                    )
                except ICConnectionError as err:
                    self.writer.write(
                        "error",
                        probe=probe.id,
                        phase=phase,
                        command=command,
                        request_seq=seq,
                        kind="connection",
                        message=str(err),
                    )
                    return False
                else:
                    self.writer.write(
                        "response",
                        probe=probe.id,
                        phase=phase,
                        command=command,
                        request_seq=seq,
                        payload=response,
                    )
                    objects.setdefault(probe.id, []).extend(_object_names(response))
        return True

    async def close(self) -> None:
        if self.conn is not None:
            conn, self.conn = self.conn, None
            conn.set_disconnect_callback(None)
            await conn.disconnect()

    async def watch(self, deadline: float) -> None:
        """Record notifications until ``deadline``; reconnect after a loss."""
        while (remaining := deadline - time.monotonic()) > 0:
            if self.conn is not None and self.conn.connected:
                try:
                    await asyncio.wait_for(self.lost.wait(), remaining)
                except TimeoutError:
                    return
            if not self.options.reconnect:
                return
            await self._reconnect(deadline)

    async def _reconnect(self, deadline: float) -> None:
        lost_at = time.monotonic()
        await self.close()
        attempts = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(
                min(self.options.reconnect_delay, max(deadline - time.monotonic(), 0))
            )
            if time.monotonic() >= deadline:
                return
            attempts += 1
            was_connected = self.ever_connected
            if await self.connect(phase="reconnect"):
                if was_connected:
                    self.writer.write(
                        "event",
                        event="reconnected",
                        detail={
                            "outage_seconds": round(time.monotonic() - lost_at, 3),
                            "attempts": attempts,
                        },
                    )
                else:
                    # The first connect failed: this is the first connection.
                    self.writer.write(
                        "event",
                        event="connected",
                        detail={"transport": self.options.transport, "attempts": attempts},
                    )
                if not self.probes_done:
                    # The full selected set (experimental included) has not
                    # completed yet: no connection, or a drop during the reads.
                    self.probes_done = await self.run_probes("initial", self.probes)
                else:
                    # Re-read everything: a restart may have changed state.
                    await self.run_probes(
                        "reconnect", [p for p in self.probes if not p.experimental]
                    )
                return


async def _discover(options: CaptureOptions) -> tuple[str, int | None, list[ICUnit]]:
    units = await discover_intellicenter_units(discovery_timeout=options.discovery_timeout)
    if options.host is not None:
        return options.host, options.port, units
    if len(units) != 1:
        found = ", ".join(f"{u.name} at {u.host}" for u in units) or "none"
        raise CaptureSetupError(
            f"Discovery found {len(units)} IntelliCenter units ({found}); pass --host"
        )
    unit = units[0]
    port = options.port
    if port is None:
        port = unit.ws_port if options.transport == "websocket" else unit.port
    return unit.host, port, units


async def run_capture(options: CaptureOptions) -> CaptureResult:
    """Record a capture and write the transcript and per-issue checklists.

    Only allowlisted reads are sent (see :func:`check_read_only`). The
    transcript is created exclusively: an existing one is never overwritten.
    """
    units: list[ICUnit] = []
    host = options.host
    if options.discover:
        host, port, units = await _discover(options)
        options = replace(options, host=host, port=port)
    if host is None:
        raise CaptureSetupError("A host is required (pass --host or --discover)")
    selected_issues = sorted(options.issues) if options.issues is not None else sorted(ISSUES)
    # Validates the issue numbers before anything is created or sent.
    probes = select_probes(options.issues, experimental=options.experimental)

    out_dir = Path(options.out_dir)
    path, stream_handle = _create_transcript(out_dir)
    redactor = Redactor(host, pseudonymize_names=options.pseudonymize_names)
    interrupted = False
    from .. import __version__

    with stream_handle as stream:
        writer = TranscriptWriter(stream, redactor)
        writer.header(
            {
                "created_utc": utc_now(),
                "library_version": __version__,
                "read_only": True,
                "transport": options.transport,
                "port": options.port,
                "issues": selected_issues,
                "experimental": options.experimental,
                "duration": options.duration,
                "reconnect": options.reconnect,
                "probes": [p.id for p in probes],
                "redaction": (
                    "credentials -> presence markers; contact/location fields -> <redacted>; "
                    "IP/MAC/email -> stable pseudonyms; SYSTEM SNAME -> <system-name>; "
                    "PERMIT SNAME -> <user-N>"
                    + ("; SNAME -> <name-N>" if options.pseudonymize_names else "")
                ),
            }
        )
        if options.discover:
            writer.write(
                "event",
                event="discovery",
                detail={
                    "units": [
                        {
                            "name": redactor.unit_name(u.name),
                            "host": u.host,
                            "port": u.port,
                            "ws_port": u.ws_port,
                            "model": u.model,
                        }
                        for u in units
                    ]
                },
            )
        session = _Session(options, writer, host)
        window = max(options.duration, 0)
        try:
            if await session.connect(phase="initial"):
                writer.write(
                    "event",
                    event="connected",
                    detail={"transport": options.transport, "port": options.port},
                )
                session.probes_done = await session.run_probes("initial", session.probes)
                # The passive window starts after the initial reads.
                writer.write("event", event="passive_window", detail={"seconds": window})
                await session.watch(time.monotonic() + window)
            elif options.reconnect and window > 0:
                # Keep trying for the whole window; the reads run once connected.
                writer.write("event", event="passive_window", detail={"seconds": window})
                session.lost.set()
                await session.watch(time.monotonic() + window)
        except asyncio.CancelledError:
            interrupted = True
            raise
        finally:
            await session.close()
            writer.write(
                "event",
                event="finished",
                detail={"interrupted": interrupted, "connected": session.ever_connected},
            )

    checklists = write_checklists(path, out_dir)
    return CaptureResult(path, tuple(checklists), session.ever_connected, interrupted)


def _create_transcript(out_dir: Path) -> tuple[Path, BinaryIO]:
    """Create the output directory and open a new transcript exclusively."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / TRANSCRIPT_NAME
    return path, path.open("xb")


def write_checklists(path: Path, out_dir: Path) -> list[Path]:
    """Write ``CHECKLIST-<issue>.md`` files for a transcript into ``out_dir``."""
    from ._checklist import render_checklists

    transcript = load_transcript(path)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for issue, text in render_checklists(transcript, transcript_name=path.name).items():
        checklist = out_dir / f"CHECKLIST-{issue}.md"
        checklist.write_text(text, encoding="utf-8")
        written.append(checklist)
    return written
