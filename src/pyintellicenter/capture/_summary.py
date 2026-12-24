"""Offline summaries of a transcript (no network)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from os.path import commonprefix
from typing import TYPE_CHECKING, Any

from ._probes import PROBES

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from ._transcript import Transcript


def _rows(payload: Any) -> list[Any] | None:
    if not isinstance(payload, dict):
        return None
    for key in ("objectList", "answer"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return None


def _count(payload: Any) -> int | None:
    rows = _rows(payload)
    return None if rows is None else len(rows)


def summarize_transcript(transcript: Transcript) -> dict[str, Any]:
    """Summarise probe outcomes, notifications and connection events.

    A probe sent more than once (for example after a reconnect) reports its
    latest outcome and the number of requests sent. ``reconnect_changes`` has
    one entry per reconnect (see :func:`_reconnect_changes`).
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
    return {
        "probes": probes,
        "notifications": notifications,
        "events": events,
        "reconnect_changes": _reconnect_changes(transcript.records),
    }


# --------------------------------------------------------------------------
# Differences across a reconnect
# --------------------------------------------------------------------------

RECONNECT_NOTE = (
    "Differences only: they do not show what caused them. Clocks always move, and anything "
    "can change while the connection is down."
)

_PROBE_ORDER = {probe.id: n for n, probe in enumerate(PROBES)}

# What a request asked for: its condition or query name, and the object names.
_Scope = tuple[str, tuple[str, ...]]
_NO_SCOPE: _Scope = ("", ())

# Probes whose answers show the same parameters in the same form.
_PARAM_PROBES = {p.id for p in PROBES if p.command in {"GetParamList", "RequestParamList"}}
_ABSENT: Any = object()  # the value of a key that was asked for but not in the answer


@dataclass(slots=True)
class _Seen:
    """A value the panel had at some point between two records.

    ``asked`` and ``index`` are the positions of the request and the response.
    A notification has only one position.
    """

    asked: int
    index: int
    t: Any
    value: Any


# {objnam: {key: values}}: the last values seen, more than one if their order is unknown.
_SeenValues = dict[str, dict[str, list[_Seen]]]


@dataclass(slots=True)
class _Object:
    """An object as one read showed it. ``params`` is None if unreadable."""

    asked: int
    index: int
    t: Any
    params: dict[str, Any] | None


@dataclass(slots=True)
class _Read:
    objects: dict[str, _Object]
    complete: bool  # False if some rows could not be read


@dataclass(slots=True)
class _ProbeReads:
    """The answers one probe got during one connection, per request scope."""

    first: dict[_Scope, _Read] = field(default_factory=dict)
    last: dict[_Scope, _Read] = field(default_factory=dict)
    problems: dict[_Scope, str] = field(default_factory=dict)  # scopes with no usable answer

    def answered(self, scope: _Scope, read: _Read) -> None:
        self.first.setdefault(scope, read)
        self.last[scope] = read
        self.problems.pop(scope, None)

    def failed(self, scope: _Scope, reason: str) -> None:
        if scope not in self.last:
            self.problems[scope] = reason


class _View:
    """The combined answers of one probe, and which objects they cover."""

    def __init__(self, reads: dict[_Scope, _Read], problems: dict[_Scope, str]) -> None:
        self.objects: dict[str, _Object] = {}
        self.problem = next(iter(problems.values()), None)
        self._names: set[str] = set()
        # An object may be missing from one wildcard answer and present in
        # another, so all of them are needed before "missing" means anything.
        wildcards = [read.complete for scope, read in reads.items() if _is_wildcard(scope)]
        self._all = bool(wildcards) and all(wildcards) and not any(map(_is_wildcard, problems))
        for scope, read in reads.items():
            if read.complete:
                self._names.update(scope[1])
            else:
                self.problem = self.problem or "part of the answer is not readable"
            self.objects.update(read.objects)

    def covers(self, objnam: str) -> bool:
        """Whether ``objnam`` would be in the answers if the panel had it."""
        return self._all or objnam in self._names


class _Connection:
    """What the transcript shows between two reconnects."""

    def __init__(self, event: dict[str, Any] | None = None) -> None:
        self.event = event
        self.probes: dict[str, _ProbeReads] = {}
        # Readable objects in record order, and whether a notification showed them.
        self.seen: list[tuple[bool, str, _Object]] = []
        self._requests: dict[int, tuple[int, dict[str, Any]]] = {}

    def add(self, index: int, record: dict[str, Any]) -> None:
        kind = record.get("type")
        if kind == "notification":
            rows = _object_rows(_rows(record.get("payload")) or ())
            merged: dict[str, dict[str, Any]] = {}
            for objnam, params in rows:
                if objnam is not None and params is not None:
                    merged.setdefault(objnam, {}).update(params)
            self.seen += [
                (True, objnam, _Object(index, index, record.get("t"), params))
                for objnam, params in merged.items()
            ]
            return
        if kind not in {"request", "response", "error", "probe_skipped"}:
            return
        probe, scope = record.get("probe"), _NO_SCOPE
        request_seq = record.get("request_seq")
        request = self._requests.pop(request_seq, None) if request_seq is not None else None
        if kind == "request":
            scope = _scope(record.get("payload"))
        elif request is not None:
            asked, sent = request
            probe, scope = sent.get("probe"), _scope(sent.get("payload"))
        if not isinstance(probe, str) or probe not in _PROBE_ORDER:
            return
        reads = self.probes.setdefault(probe, _ProbeReads())
        if kind == "request":
            self._requests[record["seq"]] = (index, record)
            reads.failed(scope, "no response recorded")
        elif kind == "probe_skipped":
            reads.failed(scope, f"not sent: {record.get('reason')}")
        elif kind == "error":
            code = f" {record.get('code')}" if record.get("kind") == "response" else ""
            reads.failed(scope, f"read failed: {record.get('kind')}{code}")
        elif request is None:
            reads.failed(scope, "the response matches no request on this connection")
        else:
            keys = _asked_keys(sent.get("payload")) if probe in _PARAM_PROBES else {}
            result = _read(asked, index, record, keys)
            if isinstance(result, _Read):
                reads.answered(scope, result)
                if probe in _PARAM_PROBES:
                    self.seen += [(False, name, obj) for name, obj in result.objects.items()]
            else:
                reads.failed(scope, result)


def _scope(payload: Any) -> _Scope:
    if not isinstance(payload, dict):
        return _NO_SCOPE
    entries = payload.get("objectList")
    names = [
        entry["objnam"]
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("objnam"), str)
    ]
    query = payload.get("queryName")
    if isinstance(query, str):
        return query, ("ALL",)
    condition = payload.get("condition")
    return condition if isinstance(condition, str) else "", tuple(names)


def _asked_keys(payload: Any) -> dict[str, list[str]]:
    """Return ``{objnam: keys}`` of a parameter request."""
    entries = payload.get("objectList") if isinstance(payload, dict) else None
    asked: dict[str, list[str]] = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("objnam"), str):
            keys = entry.get("keys")
            asked.setdefault(entry["objnam"], []).extend(
                key for key in (keys if isinstance(keys, list) else []) if isinstance(key, str)
            )
    return asked


def _is_wildcard(scope: _Scope) -> bool:
    return "INCR" in scope[1] or "ALL" in scope[1]


def _object_rows(rows: Iterable[Any]) -> Iterable[tuple[str | None, dict[str, Any] | None]]:
    for row in rows:
        objnam = row.get("objnam") if isinstance(row, dict) else None
        params = row.get("params") if isinstance(row, dict) else None
        yield (
            objnam if isinstance(objnam, str) else None,
            params if isinstance(params, dict) else None,
        )


def _read(
    asked: int, index: int, record: dict[str, Any], keys: dict[str, list[str]]
) -> _Read | str:
    """Return the objects of a response, or why it cannot be compared."""
    payload = record.get("payload")
    rows = _rows(payload)
    if isinstance(payload, dict) and payload.get("response", "200") != "200":
        return "the answer is not a 200 response"
    if rows is None:
        return "the answer has no object list"
    read = _Read({}, True)
    for objnam, params in _object_rows(rows):
        if objnam is None or params is None:
            read.complete = False
        if objnam is None:
            continue
        known = read.objects.get(objnam)
        if known is None:
            read.objects[objnam] = _Object(
                asked, index, record.get("t"), None if params is None else dict(params)
            )
        elif known.params is not None and params is not None:
            known.params.update(params)
    if rows and not read.objects:
        return "the answer has no readable objects"
    everywhere = [*keys.get("INCR", ()), *keys.get("ALL", ())]
    for objnam, obj in read.objects.items():
        if obj.params is not None:
            for key in (*everywhere, *keys.get(objnam, ())):
                obj.params.setdefault(key, _ABSENT)
    return read


def _add_seen(values: _SeenValues, objnam: str, obj: _Object) -> None:
    known = values.setdefault(objnam, {})
    for key, value in (obj.params or {}).items():
        # Anything recorded before this one was asked for is older.
        overlapping = [seen for seen in known.get(key, ()) if seen.index >= obj.asked]
        known[key] = [*overlapping, _Seen(obj.asked, obj.index, obj.t, value)]


def _reconnect_changes(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare what the transcript showed before and after each reconnect.

    For every ``reconnected`` event, each probe's last successful read before
    it is compared with the probe's first successful read after it. If a later
    notification, or a later read by another parameter probe, showed another
    value before the disconnect, that value counts. A key that was asked for
    but is not in the answer counts as absent. Whether an object exists
    is judged from the probe's own reads.

    A notification recorded between a request and its response may be older or
    newer than that response: the recorder writes notifications as they arrive
    and a response slightly later. If the two disagree, the value before the
    disconnect is unknown and the key is listed as ``unclear``.

    Differences are reported without any claim about their cause. Only the
    probes in ``PROBES`` are compared. Each entry has:

    - ``t`` and ``outage_seconds`` of the reconnect;
    - ``probes``: ``{probe: result}`` for the probes read on both sides, with
      ``changed`` (``{objnam: {key: {"before", "before_t", "after",
      "after_t"}}}``, without the value of a side where the key was absent),
      ``unclear`` (``{objnam: {key: {"before": [{"value", "t"}], "after",
      "after_t"}}}``, see above), ``appeared`` and ``disappeared`` objects,
      ``not_compared`` objects (on one side only, but the other side did not
      ask for them or could not be read) and ``incomplete`` (why part of a
      read is missing, or None);
    - ``not_compared``: ``{probe: reason}`` for the other probes.
    """
    connections = [_Connection()]
    for index, record in enumerate(records):
        if record.get("type") == "event" and record.get("event") == "reconnected":
            connections.append(_Connection(record))
        else:
            connections[-1].add(index, record)

    changes: list[dict[str, Any]] = []
    before: dict[str, _View] = {}
    unread: dict[str, str] = {}  # probes without any successful read so far
    notified: _SeenValues = {}
    seen_values: _SeenValues = {}  # notifications and parameter reads
    for connection in connections:
        if connection.event is not None:
            detail = connection.event.get("detail")
            entry: dict[str, Any] = {
                "t": connection.event.get("t"),
                "outage_seconds": detail.get("outage_seconds") if detail else None,
                "probes": {},
                "not_compared": {},
            }
            seen = before.keys() | unread.keys() | connection.probes.keys()
            for probe in sorted(seen, key=_PROBE_ORDER.__getitem__):
                reads = connection.probes.get(probe)
                if reads is None:
                    entry["not_compared"][probe] = "not read again after the reconnect"
                elif not reads.first:
                    reason = next(iter(reads.problems.values()), "no answer")
                    entry["not_compared"][probe] = f"after the outage: {reason}"
                elif probe not in before:
                    reason = unread.get(probe, "not read")
                    entry["not_compared"][probe] = f"before the outage: {reason}"
                else:
                    after = _View(reads.first, reads.problems)
                    entry["probes"][probe] = _compare(
                        before[probe], after, seen_values if probe in _PARAM_PROBES else notified
                    )
            changes.append(entry)
        for probe, reads in connection.probes.items():
            if reads.last:
                before[probe] = _View(reads.last, reads.problems)
                unread.pop(probe, None)
            elif probe not in before:
                unread[probe] = next(iter(reads.problems.values()), "no answer")
        for is_notification, objnam, obj in connection.seen:
            _add_seen(seen_values, objnam, obj)
            if is_notification:
                _add_seen(notified, objnam, obj)
    return changes


def _compare(before: _View, after: _View, seen: _SeenValues) -> dict[str, Any]:
    problems = [
        f"{when} the outage: {view.problem}"
        for when, view in (("before", before), ("after", after))
        if view.problem
    ]
    result: dict[str, Any] = {
        "changed": {},
        "unclear": {},
        "appeared": [],
        "disappeared": [],
        "not_compared": [],
        "incomplete": "; ".join(problems) or None,
    }
    for objnam in sorted(before.objects.keys() | after.objects.keys()):
        old, new = before.objects.get(objnam), after.objects.get(objnam)
        if old is None:
            result["appeared" if before.covers(objnam) else "not_compared"].append(objnam)
        elif new is None:
            result["disappeared" if after.covers(objnam) else "not_compared"].append(objnam)
        elif old.params is None or new.params is None:
            result["not_compared"].append(objnam)
        else:
            changed, unclear = _changed_params(old, new, seen.get(objnam, {}))
            if changed:
                result["changed"][objnam] = changed
            if unclear:
                result["unclear"][objnam] = unclear
    return result


def _side(name: str, value: Any, t: Any, t_name: str | None = None) -> dict[str, Any]:
    side = {t_name or f"{name}_t": t}
    return side if value is _ABSENT else {name: value, **side}


def _changed_params(
    old: _Object, new: _Object, seen: dict[str, list[_Seen]]
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return the changed keys, and those whose value before is unclear."""
    assert old.params is not None and new.params is not None
    changed: dict[str, dict[str, Any]] = {}
    unclear: dict[str, dict[str, Any]] = {}
    for key in sorted(old.params.keys() | new.params.keys()):
        own = _Seen(old.asked, old.index, old.t, old.params.get(key, _ABSENT))
        last = [value for value in seen.get(key, ()) if value.index > own.asked]
        # Add the probe's own read, unless it is listed already or something is newer.
        if all(value.asked <= own.index != value.index for value in last):
            last.append(own)
        after = _side("after", new.params.get(key, _ABSENT), new.t)
        latest = max(last, key=lambda value: value.index)
        if any(value.value != latest.value for value in last):
            unclear[key] = {"before": [_side("value", v.value, v.t, "t") for v in last], **after}
        elif latest.value != new.params.get(key, _ABSENT):
            changed[key] = _side("before", latest.value, latest.t) | after
    return changed, unclear


def _name(value: str) -> str:
    """Return ``value`` with control characters and line breaks escaped."""
    return json.dumps(value)[1:-1]


def _shown(values: list[tuple[Any, Any]]) -> list[str]:
    """Return ``(value, t)`` pairs as text. Long values are cut near their first difference."""
    texts = ["" if v is _ABSENT else json.dumps(v, sort_keys=True) for v, _ in values]
    present = [text for text in texts if text]
    start = max(0, len(commonprefix(present)) - 50) if len(present) > 1 else 0
    shown = []
    for text, (_, t) in zip(texts, values, strict=True):
        if not text:
            shown.append(f"absent (t={t})")
            continue
        if len(text) > 200:
            part = f"{'...' if start else ''}{text[start : start + 200]}"
            more = "..." if start + 200 < len(text) else ""
            text = f"{part}{more} ({len(text)} characters)"
        shown.append(f"{text} (t={t})")
    return shown


def _changed_text(sides: dict[str, Any]) -> str:
    before, after = _shown(
        [(sides.get(side, _ABSENT), sides.get(f"{side}_t")) for side in ("before", "after")]
    )
    return f"{before} -> {after}"


def _unclear_text(sides: dict[str, Any]) -> str:
    *before, after = _shown(
        [(value.get("value", _ABSENT), value["t"]) for value in sides["before"]]
        + [(sides.get("after", _ABSENT), sides.get("after_t"))]
    )
    return f"{' or '.join(before)}, order unknown -> {after}"


def format_reconnect_change(
    change: dict[str, Any], probes: Collection[str] | None = None
) -> list[str]:
    """Return readable lines for one ``reconnect_changes`` entry.

    ``probes`` limits the lines to those probe ids.
    """
    lines = [f"Reconnect at t={change['t']} (outage {change['outage_seconds']} s):"]
    same = []
    for probe, result in change["probes"].items():
        if probes is not None and probe not in probes:
            continue
        found = [
            f"    {_name(objnam)} {_name(key)}: {_changed_text(sides)}"
            for objnam, changed in result["changed"].items()
            for key, sides in changed.items()
        ]
        found += [
            f"    {_name(objnam)} {_name(key)}: {_unclear_text(sides)}"
            for objnam, unclear in result["unclear"].items()
            for key, sides in unclear.items()
        ]
        for label, key in (
            ("only in the read before", "disappeared"),
            ("only in the read after", "appeared"),
            ("not compared (one read did not ask for it or is not readable)", "not_compared"),
        ):
            if result[key]:
                found.append(f"    {label}: {', '.join(map(_name, result[key]))}")
        if result["incomplete"]:
            found.append(f"    part of this probe was not compared: {_name(result['incomplete'])}")
        if found:
            lines += [f"  {probe}:", *found]
        else:
            same.append(probe)
    if same:
        lines.append(f"  No difference: {', '.join(same)}")
    skipped = [
        f"    {probe}: {_name(reason)}"
        for probe, reason in change["not_compared"].items()
        if probes is None or probe in probes
    ]
    if skipped:
        lines += ["  Not compared:", *skipped]
    return lines
