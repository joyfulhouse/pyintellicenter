"""Typed read-only observations of supplied panel data; no device support is implied.

These parsers interpret data the caller already holds (model objects or
response frames). They perform no network I/O, send no commands, and provide no
writers. Every record keeps a detached ``raw`` copy so unknown values, field
presence, nulls and JSON types survive; values without a validated wire
encoding are exposed raw rather than mapped to guessed enums or booleans.

Credential keys (``PASSWRD``, ``password``, ``passcode``; case-insensitive, at
any depth) are removed from every stored copy. A caller that logs the original
response must still redact at its own boundary.

Evidence boundaries are documented per issue in docs/ACCESS_CAPABILITIES.md
(#105), docs/ALERT_PREFERENCES.md (#102), docs/STORED_HISTORY.md (#101),
docs/INTELLIBLUE.md (#103) and docs/SCHEDULE_MANAGEMENT.md (#99).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import time
from typing import TYPE_CHECKING, Any

from ._redaction import _drop_credentials
from .attributes import CHEM_TYPE, NULL_OBJNAM, OBJTYP_ATTR, SUBTYP_ATTR

if TYPE_CHECKING:
    from .model import PoolObject

__all__ = [
    "KNOWN_CHEMISTRY_SUBTYPES",
    "KNOWN_SCHEDULE_DAYS",
    "KNOWN_SCHEDULE_TIME_MODES",
    "ChemistryObservation",
    "HistoryObservation",
    "PermissionRecord",
    "QueryObservation",
    "ScheduleInfo",
    "observe_chemistry",
    "observe_history_frames",
    "observe_permission",
    "observe_query_response",
    "observe_remotes_response",
    "observe_schedule",
    "observe_status_message_flags_response",
]

# Chemistry subtypes the library already models (IntelliChlor, IntelliChem).
KNOWN_CHEMISTRY_SUBTYPES = frozenset({"ICHLOR", "ICHEM"})

# Weekday letters documented by the existing DAY helper, Monday through Sunday.
KNOWN_SCHEDULE_DAYS = "MTWRFAU"

# START/STOP spellings recognized exactly. The STOP attribute comment spells
# the absolute mode ``ABSTIME``; that spelling is not validated and stays raw.
KNOWN_SCHEDULE_TIME_MODES = frozenset({"ABSTIM", "SRIS", "SSET"})

_SUCCESS_CODE = "200"
_CLOCK_RE = re.compile(r"([0-9]{2}),([0-9]{2}),([0-9]{2})")


def _pool_object_params(obj: PoolObject) -> dict[str, Any]:
    """Rebuild a parameter mapping from a model object for these parsers.

    OBJTYP is always included; SUBTYP only when the object has one, so a
    missing subtype stays missing rather than becoming null.
    """
    params: dict[str, Any] = {OBJTYP_ATTR: obj.objtype}
    if obj.subtype is not None:
        params[SUBTYP_ATTR] = obj.subtype
    params.update(obj.properties)
    return params


def _params(params: Any) -> dict[str, Any]:
    """Return a detached, credential-free dict, or {} for non-mappings."""
    if not isinstance(params, Mapping):
        return {}
    result: dict[str, Any] = _drop_credentials(params)
    return result


def _on_off(value: Any) -> bool | None:
    """Map only the exact ON/OFF strings; anything else is unknown."""
    if value == "ON" and isinstance(value, str):
        return True
    if value == "OFF" and isinstance(value, str):
        return False
    return None


# ============================================================
# Permissions (#105)
# ============================================================


@dataclass(frozen=True, slots=True)
class PermissionRecord:
    """One ``OBJTYP = PERMIT`` object, read-only and passcode-free.

    The passcode is never stored. ``passcode_present`` is True for a nonempty
    string, False for an empty string, and None when the field is missing, not
    a string, or echoes its own key name. ENABLE, SHOMNU, TIMOUT and SUBTYP
    have no validated encoding; they are returned raw. No role, administrator
    or authorization boolean is derived: a record does not prove that the
    panel enforces anything, nor that the caller holds any authority.
    """

    # Holds dicts: explicitly unhashable instead of failing inside hash().
    __hash__ = None  # type: ignore[assignment]

    objnam: Any
    passcode_present: bool | None
    echoed_keys: tuple[str, ...]
    _raw: dict[str, Any] = field(repr=False)

    @property
    def raw(self) -> dict[str, Any]:
        """Detached fields with credential keys removed."""
        return deepcopy(self._raw)

    @property
    def enable(self) -> Any:
        """Raw ENABLE; not an enabled/administrator claim."""
        return deepcopy(self._raw.get("ENABLE"))

    @property
    def show_menu(self) -> Any:
        """Raw SHOMNU; encoding and masks are unknown."""
        return deepcopy(self._raw.get("SHOMNU"))

    @property
    def timeout(self) -> Any:
        """Raw TIMOUT; units and sentinels are unverified."""
        return deepcopy(self._raw.get("TIMOUT"))

    @property
    def subtype(self) -> Any:
        """Raw SUBTYP; historical ADV/BASIC labels are not validated authority."""
        return deepcopy(self._raw.get("SUBTYP"))


def observe_permission(objnam: Any, params: Mapping[str, Any] | None) -> PermissionRecord:
    """Interpret one supplied PERMIT parameter mapping without network I/O."""
    passcode_present: bool | None = None
    if isinstance(params, Mapping) and "PASSWRD" in params:
        value = params["PASSWRD"]
        if isinstance(value, str) and value != "PASSWRD":
            passcode_present = value != ""
    raw = _params(params)
    echoed = tuple(key for key, value in raw.items() if isinstance(value, str) and value == key)
    return PermissionRecord(
        objnam=deepcopy(objnam),
        passcode_present=passcode_present,
        echoed_keys=echoed,
        _raw=raw,
    )


# ============================================================
# GetQuery envelopes: GetRemotes (#105), GetStatusMessageFlags (#102)
# ============================================================


@dataclass(frozen=True, slots=True)
class QueryObservation:
    """One ``GetQuery`` response envelope, preserved without interpretation.

    ``supported`` is True only for an explicit ``response == "200"`` (string)
    whose queryName matches or is absent and whose ``answer`` is present,
    non-null and nonempty. It is otherwise None, never False: an error code,
    empty answer or timeout is recorded raw and does not prove the query is
    unsupported. Answer contents (remote records, alert flags) have no
    validated schema; no defaults or flag meanings are applied.
    """

    # Holds dicts: explicitly unhashable instead of failing inside hash().
    __hash__ = None  # type: ignore[assignment]

    expected_query_name: str
    query_name: Any
    response_code: Any
    message_id: Any
    answer_present: bool
    supported: bool | None
    _raw: dict[str, Any] = field(repr=False)

    @property
    def raw(self) -> dict[str, Any]:
        """Detached response with credential keys removed."""
        return deepcopy(self._raw)

    @property
    def answer(self) -> Any:
        """Raw ``answer`` (credential keys removed), or None when absent."""
        return deepcopy(self._raw.get("answer"))


def observe_query_response(
    response: Mapping[str, Any] | None, *, query_name: str
) -> QueryObservation:
    """Interpret one supplied ``GetQuery`` response; sends nothing."""
    raw = _params(response)
    answer_present = "answer" in raw
    answer = raw.get("answer")
    returned_name = raw.get("queryName")
    supported: bool | None = None
    if (
        isinstance(raw.get("response"), str)
        and raw["response"] == _SUCCESS_CODE
        and ("queryName" not in raw or returned_name == query_name)
        and answer_present
        and answer is not None
        and not (isinstance(answer, (list, dict, str)) and len(answer) == 0)
    ):
        supported = True
    return QueryObservation(
        expected_query_name=query_name,
        query_name=deepcopy(returned_name),
        response_code=deepcopy(raw.get("response")),
        message_id=deepcopy(raw.get("messageID")),
        answer_present=answer_present,
        supported=supported,
        _raw=raw,
    )


def observe_remotes_response(response: Mapping[str, Any] | None) -> QueryObservation:
    """Envelope for a supplied ``GetRemotes`` response (physical remotes, not cloud users)."""
    return observe_query_response(response, query_name="GetRemotes")


def observe_status_message_flags_response(
    response: Mapping[str, Any] | None,
) -> QueryObservation:
    """Envelope for a supplied ``GetStatusMessageFlags`` response (alert settings)."""
    return observe_query_response(response, query_name="GetStatusMessageFlags")


# ============================================================
# Stored history (#101)
# ============================================================


@dataclass(frozen=True, slots=True)
class HistoryObservation:
    """Frames correlated to one ``ReadHistoryMessage`` request ID.

    ``complete`` is always None: no terminal marker, paging rule or empty-range
    contract is established, so neither an acknowledgement nor an empty
    ``objectList`` proves completion. Samples are not interpreted. Keep history
    outside ``PoolModel``; never merge it into live state.
    """

    # Holds dicts: explicitly unhashable instead of failing inside hash().
    __hash__ = None  # type: ignore[assignment]

    message_id: str
    frame_count: int
    uncorrelated_frame_count: int
    response_codes: tuple[Any, ...]
    complete: None
    _frames: tuple[dict[str, Any], ...] = field(repr=False)

    @property
    def frames(self) -> list[dict[str, Any]]:
        """Detached correlated frames with credential keys removed."""
        return deepcopy(list(self._frames))

    @property
    def object_lists(self) -> list[Any]:
        """Raw ``objectList`` value of each correlated frame that has one."""
        return [deepcopy(frame["objectList"]) for frame in self._frames if "objectList" in frame]


def observe_history_frames(
    frames: Iterable[Mapping[str, Any]], *, message_id: str
) -> HistoryObservation:
    """Correlate supplied frames by ``messageID``; others are counted, not kept."""
    correlated: list[dict[str, Any]] = []
    uncorrelated = 0
    for frame in frames:
        if (
            isinstance(frame, Mapping)
            and isinstance(frame.get("messageID"), str)
            and frame["messageID"] == message_id
        ):
            correlated.append(_params(frame))
        else:
            uncorrelated += 1
    return HistoryObservation(
        message_id=message_id,
        frame_count=len(correlated),
        uncorrelated_frame_count=uncorrelated,
        response_codes=tuple(deepcopy(frame.get("response")) for frame in correlated),
        complete=None,
        _frames=tuple(correlated),
    )


# ============================================================
# Chemistry / IntelliBlue candidates (#103)
# ============================================================


@dataclass(frozen=True, slots=True)
class ChemistryObservation:
    """One chemistry object's raw identity and association fields.

    ``known_subtype`` is True only for ``OBJTYP == "CHEM"`` with a subtype in
    :data:`KNOWN_CHEMISTRY_SUBTYPES`. ``unrecognized_subtype`` marks every
    other CHEM object (including missing SUBTYP) as a candidate for review; it
    is not an IntelliBlue identification. OPSTATE has no validated wire enum
    and is never mapped to purifying, bypass or protected categories.
    """

    # Holds dicts: explicitly unhashable instead of failing inside hash().
    __hash__ = None  # type: ignore[assignment]

    objnam: Any
    known_subtype: bool
    unrecognized_subtype: bool
    _raw: dict[str, Any] = field(repr=False)

    @property
    def raw(self) -> dict[str, Any]:
        """Detached fields with credential keys removed."""
        return deepcopy(self._raw)

    @property
    def objtype(self) -> Any:
        """Raw OBJTYP."""
        return deepcopy(self._raw.get("OBJTYP"))

    @property
    def subtype(self) -> Any:
        """Raw SUBTYP."""
        return deepcopy(self._raw.get("SUBTYP"))

    @property
    def body(self) -> Any:
        """Raw BODY reference; no relationship is resolved."""
        return deepcopy(self._raw.get("BODY"))

    @property
    def pump(self) -> Any:
        """Raw PUMP reference; no relationship is resolved."""
        return deepcopy(self._raw.get("PUMP"))

    @property
    def time(self) -> Any:
        """Raw TIME; units and range are unknown."""
        return deepcopy(self._raw.get("TIME"))

    @property
    def opstate(self) -> Any:
        """Raw OPSTATE; not mapped to any category."""
        return deepcopy(self._raw.get("OPSTATE"))


def observe_chemistry(objnam: Any, params: Mapping[str, Any] | None) -> ChemistryObservation:
    """Interpret one supplied chemistry parameter mapping without network I/O."""
    raw = _params(params)
    is_chem = isinstance(raw.get("OBJTYP"), str) and raw["OBJTYP"] == CHEM_TYPE
    subtype = raw.get("SUBTYP")
    known = is_chem and isinstance(subtype, str) and subtype in KNOWN_CHEMISTRY_SUBTYPES
    return ChemistryObservation(
        objnam=deepcopy(objnam),
        known_subtype=known,
        unrecognized_subtype=is_chem and not known,
        _raw=raw,
    )


# ============================================================
# Schedules (#99, read half)
# ============================================================


@dataclass(frozen=True, slots=True)
class ScheduleInfo:
    """Read-only view of one SCHED object; not a write specification.

    ``days`` lists recognized MTWRFAU letters in first-seen order; any other
    characters are kept in ``unknown_day_chars`` and ``raw_days``.
    ``start_time``/``stop_time`` parse TIME/TIMOUT only when strictly
    ``HH,MM,SS`` within 00:00:00-23:59:59. They are naive panel wall-clock
    field values: no timezone, DST, sun-relative (START/STOP mode) or overnight
    rollover semantics are applied. ``enabled`` (STATUS) and ``active`` (ACT)
    are independent and map only exact ON/OFF; anything else is None.
    Remaining fields are raw.
    """

    # Holds dicts: explicitly unhashable instead of failing inside hash().
    __hash__ = None  # type: ignore[assignment]

    objnam: str
    name: str | None
    circuit: str | None
    days: tuple[str, ...]
    unknown_day_chars: tuple[str, ...]
    start_time: time | None
    stop_time: time | None
    start_mode_known: bool
    stop_mode_known: bool
    enabled: bool | None
    active: bool | None
    _raw: dict[str, Any] = field(repr=False)

    @property
    def raw(self) -> dict[str, Any]:
        """Detached fields, including any not modelled here."""
        return deepcopy(self._raw)

    def _get(self, key: str) -> Any:
        return deepcopy(self._raw.get(key))

    @property
    def raw_days(self) -> Any:
        """Raw DAY."""
        return self._get("DAY")

    @property
    def raw_start_time(self) -> Any:
        """Raw TIME."""
        return self._get("TIME")

    @property
    def raw_stop_time(self) -> Any:
        """Raw TIMOUT."""
        return self._get("TIMOUT")

    @property
    def start_mode(self) -> Any:
        """Raw START mode."""
        return self._get("START")

    @property
    def stop_mode(self) -> Any:
        """Raw STOP mode."""
        return self._get("STOP")

    @property
    def raw_status(self) -> Any:
        """Raw STATUS (enabled state)."""
        return self._get("STATUS")

    @property
    def raw_active(self) -> Any:
        """Raw ACT (currently running)."""
        return self._get("ACT")

    @property
    def vacation_only(self) -> Any:
        """Raw VACFLO."""
        return self._get("VACFLO")

    @property
    def vacation_time(self) -> Any:
        """Raw VACTIM."""
        return self._get("VACTIM")

    @property
    def heater(self) -> Any:
        """Raw HEATER; sentinels such as ``00000`` are not interpreted."""
        return self._get("HEATER")

    @property
    def low_temp(self) -> Any:
        """Raw LOTMP."""
        return self._get("LOTMP")

    @property
    def high_temp(self) -> Any:
        """Raw HITMP."""
        return self._get("HITMP")

    @property
    def single(self) -> Any:
        """Raw SINGLE."""
        return self._get("SINGLE")

    @property
    def dont_stop(self) -> Any:
        """Raw DNTSTP."""
        return self._get("DNTSTP")


def _parse_clock(value: Any) -> time | None:
    if not isinstance(value, str):
        return None
    match = _CLOCK_RE.fullmatch(value)
    if match is None:
        return None
    hour, minute, second = (int(part) for part in match.groups())
    if hour > 23 or minute > 59 or second > 59:
        return None
    return time(hour, minute, second)


def _parse_days(value: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if not isinstance(value, str):
        return (), ()
    known: list[str] = []
    unknown: list[str] = []
    for char in value:
        bucket = known if char in KNOWN_SCHEDULE_DAYS else unknown
        if char not in bucket:
            bucket.append(char)
    return tuple(known), tuple(unknown)


def _mode_known(value: Any) -> bool:
    return isinstance(value, str) and value in KNOWN_SCHEDULE_TIME_MODES


def observe_schedule(objnam: str, params: Mapping[str, Any] | None) -> ScheduleInfo:
    """Interpret one supplied SCHED parameter mapping without network I/O."""
    raw = _params(params)
    name = raw.get("SNAME")
    circuit = raw.get("CIRCUIT")
    days, unknown_days = _parse_days(raw.get("DAY"))
    return ScheduleInfo(
        objnam=objnam,
        name=name if isinstance(name, str) else None,
        circuit=circuit
        if isinstance(circuit, str) and circuit and circuit != NULL_OBJNAM
        else None,
        days=days,
        unknown_day_chars=unknown_days,
        start_time=_parse_clock(raw.get("TIME")),
        stop_time=_parse_clock(raw.get("TIMOUT")),
        start_mode_known=_mode_known(raw.get("START")),
        stop_mode_known=_mode_known(raw.get("STOP")),
        enabled=_on_off(raw.get("STATUS")),
        active=_on_off(raw.get("ACT")),
        _raw=raw,
    )
