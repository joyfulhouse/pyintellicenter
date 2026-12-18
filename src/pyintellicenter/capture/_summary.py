"""Offline summaries of a transcript (no network)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ._transcript import Transcript


def _count(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    for key in ("objectList", "answer"):
        value = payload.get(key)
        if isinstance(value, list):
            return len(value)
    return None


def summarize_transcript(transcript: Transcript) -> dict[str, Any]:
    """Summarise probe outcomes, notifications and connection events.

    A probe sent more than once (for example after a reconnect) reports its
    latest outcome and the number of requests sent.
    """
    probes: dict[str, dict[str, Any]] = {}
    notifications: dict[str, set[str]] = {}
    events: list[dict[str, Any]] = []
    for record in transcript.records:
        kind = record.get("type")
        probe = record.get("probe")
        if kind == "request" and isinstance(probe, str):
            info = probes.setdefault(probe, {"requests": 0})
            info["requests"] += 1
            info["status"] = "no_response"
            info["command"] = record.get("command")
        elif kind == "response" and isinstance(probe, str):
            info = probes.setdefault(probe, {"requests": 0})
            payload = record.get("payload")
            code = payload.get("response") if isinstance(payload, dict) else None
            info.update(status="ok", code=code)
            info["objects"] = _count(record.get("payload"))
        elif kind == "error" and isinstance(probe, str):
            info = probes.setdefault(probe, {"requests": 0})
            info.update(status="error", kind=record.get("kind"), code=record.get("code"))
            info.pop("objects", None)
        elif kind == "probe_skipped" and isinstance(probe, str):
            probes.setdefault(probe, {"requests": 0}).update(
                status="skipped", reason=record.get("reason")
            )
        elif kind == "notification":
            payload = record.get("payload")
            rows = payload.get("objectList") if isinstance(payload, dict) else None
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and isinstance(row.get("objnam"), str):
                    params = row.get("params")
                    keys = notifications.setdefault(row["objnam"], set())
                    if isinstance(params, dict):
                        keys.update(str(k) for k in params)
        elif kind == "event":
            events.append(
                {"t": record.get("t"), "event": record.get("event"), "detail": record.get("detail")}
            )
    return {"probes": probes, "notifications": notifications, "events": events}
