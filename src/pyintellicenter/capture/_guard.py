"""Read-only allowlist enforced on every request the capture tool sends."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..exceptions import ICError

#: Named ``GetQuery`` reads the tool may send. Anything else is refused.
READ_ONLY_QUERIES = frozenset(
    {
        "GetConfiguration",
        "GetHardwareDefinition",
        "GetCircuitTypes",
        "GetRemotes",
        "GetStatusMessageFlags",
    }
)

_PARAM_LIST_COMMANDS = frozenset({"getparamlist", "requestparamlist"})
_PARAM_LIST_FIELDS = frozenset({"condition", "objectList"})
_OBJECT_ENTRY_FIELDS = frozenset({"objnam", "keys"})


class ReadOnlyViolation(ICError):
    """A request outside the capture tool's read-only allowlist was refused.

    Raised before anything is written to the socket.
    """


def _check_object_list(command: str, value: Any) -> None:
    if not isinstance(value, list):
        raise ReadOnlyViolation(f"{command}: objectList must be a list")
    for entry in value:
        if not isinstance(entry, Mapping):
            raise ReadOnlyViolation(f"{command}: objectList entries must be objects")
        extra = set(entry) - _OBJECT_ENTRY_FIELDS
        if extra:
            # "params" is how SetParamList carries values; never allow it.
            raise ReadOnlyViolation(f"{command}: objectList entry has fields {sorted(extra)}")
        if not isinstance(entry.get("objnam"), str):
            raise ReadOnlyViolation(f"{command}: objectList entry needs a string objnam")
        keys = entry.get("keys", [])
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise ReadOnlyViolation(f"{command}: keys must be a list of strings")


def check_read_only(command: str, fields: Mapping[str, Any]) -> None:
    """Raise :class:`ReadOnlyViolation` unless the request is an allowlisted read.

    Allowed shapes:

    - ``GetParamList`` / ``RequestParamList`` with only ``condition`` and an
      ``objectList`` of ``{"objnam", "keys"}`` entries (no ``params``).
    - ``GetQuery`` with a :data:`READ_ONLY_QUERIES` name and string arguments.
    - ``ReadHistoryMessage`` with string ``timeStart`` and ``timeEnd`` only.

    Every ``Set*``, ``Create*``, ``Delete*``, ``ClearParam`` and
    ``ReleaseParamList`` command, and every unknown command, is refused.
    """
    if not isinstance(command, str) or not command:
        raise ReadOnlyViolation("command must be a non-empty string")
    folded = command.casefold()
    if folded in _PARAM_LIST_COMMANDS:
        extra = set(fields) - _PARAM_LIST_FIELDS
        if extra:
            raise ReadOnlyViolation(f"{command}: unexpected fields {sorted(extra)}")
        if "condition" in fields and not isinstance(fields["condition"], str):
            raise ReadOnlyViolation(f"{command}: condition must be a string")
        _check_object_list(command, fields.get("objectList"))
        return
    if command == "GetQuery":
        extra = set(fields) - {"queryName", "arguments"}
        if extra:
            raise ReadOnlyViolation(f"GetQuery: unexpected fields {sorted(extra)}")
        name = fields.get("queryName")
        if not isinstance(name, str) or name not in READ_ONLY_QUERIES:
            raise ReadOnlyViolation(f"GetQuery: {name!r} is not an allowlisted read")
        if not isinstance(fields.get("arguments", ""), str):
            raise ReadOnlyViolation("GetQuery: arguments must be a string")
        return
    if command == "ReadHistoryMessage":
        if set(fields) != {"timeStart", "timeEnd"}:
            raise ReadOnlyViolation("ReadHistoryMessage: only timeStart and timeEnd are allowed")
        if not all(isinstance(fields[k], str) for k in ("timeStart", "timeEnd")):
            raise ReadOnlyViolation("ReadHistoryMessage: times must be strings")
        return
    raise ReadOnlyViolation(f"{command!r} is not a read-only capture command")
