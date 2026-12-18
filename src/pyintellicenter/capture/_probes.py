"""Per-issue read probes: the exact requests the capture tool may send."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..attributes import (
    CHEM_ATTRIBUTES,
    CIRCGRP_ATTRIBUTES,
    CIRCUIT_ATTRIBUTES,
    HEATER_ATTRIBUTES,
    MODULE_ATTRIBUTES,
    PANEL_ATTRIBUTES,
    PERMIT_ATTRIBUTES,
    PUMP_ATTRIBUTES,
    REMBTN_ATTRIBUTES,
    REMOTE_ATTRIBUTES,
    SCHED_ATTRIBUTES,
)

if TYPE_CHECKING:
    from ._record import CaptureOptions

Request = tuple[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class IssueInfo:
    """What a capture for one issue should contain."""

    title: str
    record_args: str
    manual: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Probe:
    """One read-only request (or subscription) and the issues it serves.

    ``subscribe_from`` names a snapshot probe whose returned object names are
    subscribed to with ``keys``. ``needs_history_times`` probes are only sent
    when the caller supplies ``timeStart``/``timeEnd`` verbatim.
    """

    id: str
    issues: tuple[int, ...]
    description: str
    command: str
    fields: Mapping[str, Any] = field(default_factory=dict)
    experimental: bool = False
    subscribe_from: str | None = None
    keys: tuple[str, ...] = ()
    needs_history_times: bool = False


def _snapshot(condition: str, keys: Iterable[str], objnam: str = "INCR") -> dict[str, Any]:
    return {"condition": condition, "objectList": [{"objnam": objnam, "keys": sorted(keys)}]}


def _named(objnam: str, keys: Iterable[str]) -> dict[str, Any]:
    return {"objectList": [{"objnam": objnam, "keys": list(keys)}]}


# Operational SYSTEM keys only; contact/location fields are never requested.
_SYSTEM_KEYS = (
    "OBJTYP",
    "VER",
    "MODE",
    "STATUS",
    "READY",
    "ENABLE",
    "SERVICE",
    "ACT",
    "ACT3",
    "ACT4",
    "AVAIL",
    "UPDATE",
    "IN",
    "PROGRESS",
    "AUTO",
    "START",
    "STOP",
    "PERMIT",
    "TIMZON",
    "TEMPNC",
    "VACFLO",
    "VACTIM",
    "HEATING",
    "VALVE",
    "MANHT",
)
_FIRMWARE_KEYS = ("VER", "UPDATE", "IN", "PROGRESS", "AUTO")
_FDR_KEYS = ("EVENTSTATUS", "EVENTID")
_CLOCK_KEYS = ("OBJTYP", "MIN", "DAY", "SOURCE", "CALIB", "DLSTIM", "CLK24A", "TIMZON", "READY")
_LIGHT_WATCH_KEYS = ("STATUS", "USE", "ACT", "LIMIT", "SET", "SYNC", "SWIM", "READY")
_ALERT_KEYS = ("OBJTYP", "SUBTYP", "SNAME", "STATUS", "PARENT", "MODE", "TIME", "READY")
_CHEM_KEYS = CHEM_ATTRIBUTES | {"OBJTYP", "OPSTATE", "PUMP", "TIME", "STATE"}
_PUMP_KEYS = (PUMP_ATTRIBUTES - {"NAME"}) | {"OBJTYP", "OPSTATE", "WATTS"}
_PUMP_WATCH_KEYS = ("STATUS", "OPSTATE", "RPM", "GPM", "PWR", "WATTS", "READY")

PROBES: tuple[Probe, ...] = (
    Probe(
        "system.snapshot",
        (132, 106, 100, 105),
        "Operational SYSTEM fields: firmware VER, READY/STATUS/SERVICE, update flags",
        "GetParamList",
        _snapshot("OBJTYP=SYSTEM", _SYSTEM_KEYS),
    ),
    Probe(
        "firmware.snapshot",
        (106,),
        "_5451 firmware fields VER, UPDATE, IN, PROGRESS, AUTO (raw)",
        "GetParamList",
        _named("_5451", _FIRMWARE_KEYS),
    ),
    Probe(
        "clock.snapshot",
        (132,),
        "SYSTIM clock objects: MIN, DAY, SOURCE, DLSTIM (restart/clock discontinuity)",
        "GetParamList",
        _snapshot("OBJTYP=SYSTIM", _CLOCK_KEYS),
    ),
    Probe(
        "panels.snapshot",
        (132, 106),
        "PANEL objects (SUBTYP, READY)",
        "GetParamList",
        _snapshot("OBJTYP=PANEL", PANEL_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "modules.snapshot",
        (132, 106, 103),
        "MODULE objects with their firmware VER and READY",
        "GetParamList",
        _snapshot("OBJTYP=MODULE", MODULE_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "fdr.snapshot",
        (107,),
        "_FDR EVENTSTATUS/EVENTID (absent fields are recorded as absent)",
        "GetParamList",
        _named("_FDR", _FDR_KEYS),
    ),
    Probe(
        "circuits.snapshot",
        (100, 104, 132),
        "All CIRCUIT objects incl. lights and groups: SUBTYP, USE, SET/SYNC/SWIM, OBJLIST",
        "GetParamList",
        _snapshot("OBJTYP=CIRCUIT", CIRCUIT_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "circgrp.snapshot",
        (100, 104),
        "CIRCGRP membership rows (PARENT, CIRCUIT, ACT, DLY, LISTORD, USE)",
        "GetParamList",
        _snapshot("OBJTYP=CIRCGRP", CIRCGRP_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "schedules.snapshot",
        (99,),
        "All SCHED objects with every known schedule field (TIME/TIMOUT and START/STOP)",
        "GetParamList",
        _snapshot("OBJTYP=SCHED", SCHED_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "heaters.snapshot",
        (99,),
        "HEATER objects referenced by schedule HEATER fields",
        "GetParamList",
        _snapshot("OBJTYP=HEATER", HEATER_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "permissions.snapshot",
        (105,),
        "PERMIT records; PASSWRD is recorded only as present/empty, never its value",
        "GetParamList",
        _snapshot("OBJTYP=PERMIT", PERMIT_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "remotes.snapshot",
        (105,),
        "REMOTE objects (panel-connected remote controllers)",
        "GetParamList",
        _snapshot("OBJTYP=REMOTE", REMOTE_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "remote_buttons.snapshot",
        (105,),
        "REMBTN remote button assignments",
        "GetParamList",
        _snapshot("OBJTYP=REMBTN", REMBTN_ATTRIBUTES | {"OBJTYP"}),
    ),
    Probe(
        "chemistry.snapshot",
        (103,),
        "All CHEM objects with SUBTYP, BODY, PUMP, TIME, OPSTATE (unknown subtypes kept)",
        "GetParamList",
        _snapshot("OBJTYP=CHEM", _CHEM_KEYS),
    ),
    Probe(
        "pumps.snapshot",
        (103,),
        "PUMP objects incl. OPSTATE and associations",
        "GetParamList",
        _snapshot("OBJTYP=PUMP", _PUMP_KEYS),
    ),
    Probe(
        "alerts.snapshot",
        (102,),
        "Active STATUS (alert) objects; these are faults, not preferences",
        "GetParamList",
        _snapshot("OBJTYP=STATUS", _ALERT_KEYS),
    ),
    Probe(
        "hardware.query",
        (103, 104, 105),
        "GetQuery GetHardwareDefinition (full object hierarchy, already used by the library)",
        "GetQuery",
        {"queryName": "GetHardwareDefinition", "arguments": ""},
    ),
    Probe(
        "configuration.query",
        (104,),
        "GetQuery GetConfiguration (bodies and circuits, already used by the library)",
        "GetQuery",
        {"queryName": "GetConfiguration", "arguments": ""},
    ),
    # Experimental: the app builds these, but the argument values are unverified.
    Probe(
        "remotes.query",
        (105,),
        "GetQuery GetRemotes with empty arguments (unverified argument shape)",
        "GetQuery",
        {"queryName": "GetRemotes", "arguments": ""},
        experimental=True,
    ),
    Probe(
        "alerts.flags_query",
        (102,),
        "GetQuery GetStatusMessageFlags with empty arguments (unverified argument shape)",
        "GetQuery",
        {"queryName": "GetStatusMessageFlags", "arguments": ""},
        experimental=True,
    ),
    Probe(
        "history.read",
        (101,),
        "ReadHistoryMessage with the timeStart/timeEnd strings you pass, sent verbatim",
        "ReadHistoryMessage",
        experimental=True,
        needs_history_times=True,
    ),
    # Subscriptions: notifications are recorded for the passive window.
    Probe(
        "system.subscribe",
        (132, 106),
        "Subscribe to _5451 firmware and READY/STATUS fields",
        "RequestParamList",
        _named("_5451", ("VER", "READY", "STATUS", "SERVICE", "UPDATE", "IN", "PROGRESS", "AUTO")),
    ),
    Probe(
        "fdr.subscribe",
        (107,),
        "Subscribe to _FDR EVENTSTATUS/EVENTID",
        "RequestParamList",
        _named("_FDR", _FDR_KEYS),
    ),
    Probe(
        "clock.subscribe",
        (132,),
        "Subscribe to SYSTIM clock objects",
        "RequestParamList",
        subscribe_from="clock.snapshot",
        keys=("MIN", "DAY", "SOURCE", "READY"),
    ),
    Probe(
        "circuits.subscribe",
        (100, 104, 132),
        "Subscribe to circuit STATUS/USE/ACT/LIMIT/SET/SYNC/SWIM",
        "RequestParamList",
        subscribe_from="circuits.snapshot",
        keys=_LIGHT_WATCH_KEYS,
    ),
    Probe(
        "circgrp.subscribe",
        (100, 104),
        "Subscribe to CIRCGRP membership rows",
        "RequestParamList",
        subscribe_from="circgrp.snapshot",
        keys=("ACT", "USE", "STATUS", "PARENT", "CIRCUIT", "LISTORD", "DLY"),
    ),
    Probe(
        "schedules.subscribe",
        (99,),
        "Subscribe to every schedule field (enabled STATUS vs running ACT)",
        "RequestParamList",
        subscribe_from="schedules.snapshot",
        keys=tuple(sorted(SCHED_ATTRIBUTES)),
    ),
    Probe(
        "chemistry.subscribe",
        (103,),
        "Subscribe to CHEM objects",
        "RequestParamList",
        subscribe_from="chemistry.snapshot",
        keys=tuple(sorted(_CHEM_KEYS - {"OBJTYP"})),
    ),
    Probe(
        "pumps.subscribe",
        (103,),
        "Subscribe to PUMP status/OPSTATE",
        "RequestParamList",
        subscribe_from="pumps.snapshot",
        keys=_PUMP_WATCH_KEYS,
    ),
    Probe(
        "alerts.subscribe",
        (102,),
        "Subscribe to STATUS (alert) objects present at start",
        "RequestParamList",
        subscribe_from="alerts.snapshot",
        keys=("STATUS", "MODE", "TIME", "SNAME"),
    ),
)

_COMMON_MANUAL = (
    "Panel firmware exactly as the Pentair app shows it (Settings > System Information):",
    "Panel model (e.g. i5P, i8PS, i10PS) and any expansion modules:",
    "How this machine reaches the panel (same LAN / VLAN / VPN):",
)

ISSUES: dict[int, IssueInfo] = {
    99: IssueInfo(
        "Panel schedule create/edit/delete APIs",
        "--issue 99 --duration 600",
        (
            "Number of schedules the Pentair app shows, and whether any are vacation-only:",
            "For each schedule: what the app shows for start/stop (time, sunrise or sunset), days, heat settings:",
            "Optional, at your discretion: if you edit a schedule in the Pentair app during the "
            "passive window, note the UTC time of each change and what you changed. The capture "
            "tool itself never sends a write.",
        ),
    ),
    100: IssueInfo(
        "App Color Set/Swim and broader Color Sync support",
        "--issue 100 --duration 600",
        (
            "Light models (GloBrite, IntelliBrite, MagicStream ...) and which group each belongs to:",
            "Optional, at your discretion: if you run Color Set, Swim or Sync from the Pentair app "
            "during the passive window, note the UTC start time and what the lights physically did.",
        ),
    ),
    101: IssueInfo(
        "ReadHistoryMessage and bounded history retrieval",
        "--issue 101 --experimental --history-start '<value>' --history-end '<value>'",
        (
            "Whether the Pentair app shows history/graphs for this panel, and over what range:",
            "Whether the app showed history while your phone had no internet (local only):",
            "The exact timeStart/timeEnd strings you passed, and why you chose that format:",
        ),
    ),
    102: IssueInfo(
        "Alert preferences with capability-aware alert metadata",
        "--issue 102 --experimental",
        (
            "Which alert/notification toggles the Pentair app shows, and their on/off state:",
            "Any alerts the app currently shows as active:",
        ),
    ),
    103: IssueInfo(
        "IntelliBlue hybrid purifier objects and pump associations",
        "--issue 103 --duration 600",
        (
            "Purifier model and firmware, and pump models:",
            "What the Pentair app shows as the purifier state during the capture (purifying, "
            "bypass, cleaning, ...) with UTC times if it changes:",
            "Whether setup required cloud registration or Bluetooth:",
        ),
    ),
    104: IssueInfo(
        "Group and equipment configuration APIs",
        "--issue 104 --duration 600",
        (
            "Groups the Pentair app shows, their members and member order:",
            "Optional, at your discretion: if you edit a group in the Pentair app during the "
            "passive window, note the UTC time and the change. The tool never sends a write.",
        ),
    ),
    105: IssueInfo(
        "Local permission roles and remote-controller administration",
        "--issue 105 --experimental",
        (
            "Whether the Pentair app asks you for a passcode on this panel (do NOT write the passcode):",
            "Whether local security is enabled in the app's settings:",
            "Physical remote controllers connected (model, e.g. iS4/iS10/QuickTouch):",
        ),
    ),
    106: IssueInfo(
        "Firmware install/decline and progress lifecycle",
        "--issue 106 --duration 3600",
        (
            "Whether the Pentair app currently offers a firmware update, and the version it offers:",
            "Optional, at your discretion: if you start or decline an update from the Pentair app "
            "while the capture runs, note each UTC time and what the app showed. Keep the capture "
            "running through the reboot.",
        ),
    ),
    107: IssueInfo(
        "FDR/FDP event status typed read-only model",
        "--issue 107 --duration 600",
        (
            "Whether the Pentair app shows an event banner or scheduled-event screen:",
            "Whether you are enrolled in a utility demand-response/FDR programme:",
        ),
    ),
    132: IssueInfo(
        "Panel power loss vs reconnect; GLOW USE is commanded, not measured",
        "--issue 132 --duration 1800",
        (
            "If you power-cycle the panel during the capture: UTC time power was cut and restored "
            "(the tool keeps reconnecting and re-reads everything):",
            "What each GloBrite light physically showed after power returned:",
        ),
    ),
}

COMMON_MANUAL = _COMMON_MANUAL


def select_probes(issues: Sequence[int] | None, *, experimental: bool) -> list[Probe]:
    """Return probes serving ``issues`` (all when None), in send order."""
    if issues is not None:
        unknown = sorted(set(issues) - set(ISSUES))
        if unknown:
            raise ValueError(f"No capture probes for issue(s) {unknown}; known: {sorted(ISSUES)}")
        wanted = set(issues)
    else:
        wanted = set(ISSUES)
    return [
        p for p in PROBES if wanted.intersection(p.issues) and (experimental or not p.experimental)
    ]


def build_requests(
    probe: Probe,
    options: CaptureOptions,
    objects_by_probe: Mapping[str, Sequence[str]],
) -> list[Request]:
    """Return the concrete requests for ``probe`` (possibly none)."""
    if probe.needs_history_times:
        if options.history_start is None or options.history_end is None:
            return []
        return [
            (probe.command, {"timeStart": options.history_start, "timeEnd": options.history_end})
        ]
    if probe.subscribe_from is not None:
        names = list(dict.fromkeys(objects_by_probe.get(probe.subscribe_from, ())))
        if not names:
            return []
        return [
            (
                probe.command,
                {"objectList": [{"objnam": name, "keys": list(probe.keys)} for name in names]},
            )
        ]
    return [(probe.command, _copy(probe.fields))]


def _copy(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _copy(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_copy(v) for v in value]
    return value


def describe_probe(probe: Probe) -> dict[str, Any]:
    """JSON-ready description of what a probe sends (for ``probes`` output)."""
    if probe.needs_history_times:
        fields: dict[str, Any] = {"timeStart": "<--history-start>", "timeEnd": "<--history-end>"}
    elif probe.subscribe_from is not None:
        fields = {
            "objectList": [
                {"objnam": f"<each object from {probe.subscribe_from}>", "keys": list(probe.keys)}
            ]
        }
    else:
        fields = _copy(probe.fields)
    return {
        "id": probe.id,
        "issues": list(probe.issues),
        "description": probe.description,
        "experimental": probe.experimental,
        "read_only": True,
        "command": probe.command,
        "fields": fields,
    }
