"""Redaction applied to everything before it reaches a transcript."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

#: Credential keys: the value is replaced by a presence/type marker only.
CREDENTIAL_KEYS = frozenset(
    {"passwrd", "password", "passcode", "token", "accesstoken", "access_token", "secret"}
)

#: Personal or location keys, redacted wherever they appear.
PERSONAL_KEYS = frozenset(
    {
        "address",
        "city",
        "zip",
        "email",
        "email2",
        "phone",
        "phone2",
        "propname",
        "locx",
        "locy",
        "country",
    }
)

#: Redacted only inside SYSTEM/SYSTIM objects, where they are personal.
#: ``STATE`` on chemistry objects and ``NAME`` elsewhere are equipment data.
SYSTEM_PERSONAL_KEYS = frozenset({"state", "name"})
SYSTEM_TYPES = frozenset({"SYSTEM", "SYSTIM"})
SYSTEM_OBJNAMS = frozenset({"_5451"})

#: Version strings are kept verbatim (no IPv4 substitution), see #106.
VERSION_KEYS = frozenset({"ver"})

_IPV4 = re.compile(
    r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.])"
)
_MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

REDACTED = "<redacted>"


def _credential_marker(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return "<redacted:empty>" if value == "" else "<redacted:present>"
    return f"<redacted:{type(value).__name__}>"


class Redactor:
    """Return redacted copies of protocol frames; inputs are never mutated.

    Pseudonyms (``<ip-1>``, ``<mac-1>``, ``<email-1>``, ``<unit-1>``,
    optionally ``<name-1>``) are stable within one instance, so related
    messages in a transcript stay correlated without exposing the value.
    Equipment object names (``objnam``) are kept: they are panel-assigned
    identifiers such as ``C0002`` and are needed to correlate evidence.
    """

    def __init__(self, host: str | None = None, *, pseudonymize_names: bool = False) -> None:
        self._host = host
        self._pseudonymize_names = pseudonymize_names
        self._tables: dict[str, dict[str, str]] = {}

    def _pseudonym(self, kind: str, value: str) -> str:
        table = self._tables.setdefault(kind, {})
        if value not in table:
            table[value] = f"<{kind}-{len(table) + 1}>"
        return table[value]

    def unit_name(self, name: str) -> str:
        """Pseudonymise an mDNS unit name (these often embed the MAC)."""
        return self._pseudonym("unit", name)

    def text(self, value: str, *, addresses: bool = True) -> str:
        """Redact network and contact identifiers inside a string."""
        if self._host:
            value = value.replace(self._host, "<host>")
        value = _MAC.sub(
            lambda m: self._pseudonym("mac", m.group(0).lower().replace("-", ":")), value
        )
        value = _EMAIL.sub(lambda m: self._pseudonym("email", m.group(0).lower()), value)
        if not addresses:
            return value
        return _IPV4.sub(lambda m: self._pseudonym("ip", m.group(0)), value)

    def redact(self, value: Any, *, _system: bool = False) -> Any:
        """Return a redacted deep copy of ``value``."""
        if isinstance(value, Mapping):
            objnam = value.get("objnam")
            objtyp = value.get("OBJTYP")
            system = (
                _system
                or (isinstance(objnam, str) and objnam in SYSTEM_OBJNAMS)
                or (isinstance(objtyp, str) and objtyp in SYSTEM_TYPES)
            )
            out: dict[Any, Any] = {}
            for key, item in value.items():
                folded = key.casefold() if isinstance(key, str) else None
                if folded in CREDENTIAL_KEYS:
                    out[key] = _credential_marker(item)
                elif item is not None and (
                    folded in PERSONAL_KEYS or (system and folded in SYSTEM_PERSONAL_KEYS)
                ):
                    out[key] = REDACTED
                elif folded == "sname" and isinstance(item, str) and system:
                    # The SYSTEM SNAME is a unique installation identifier.
                    out[key] = "<system-name>"
                elif folded == "sname" and isinstance(item, str) and self._pseudonymize_names:
                    out[key] = self._pseudonym("name", item)
                elif folded in VERSION_KEYS and isinstance(item, str):
                    # Dotted firmware versions can look like IPv4 addresses.
                    out[key] = self.text(item, addresses=False)
                else:
                    out[key] = self.redact(item, _system=system and folded == "params")
            return out
        if isinstance(value, list):
            return [self.redact(item, _system=_system) for item in value]
        if isinstance(value, tuple):
            return [self.redact(item, _system=_system) for item in value]
        if isinstance(value, str):
            return self.text(value)
        return value


def scan_for_leaks(value: Any, path: str = "$") -> list[str]:
    """Return human-readable findings for values that look unredacted."""
    findings: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{path}.{key}"
            folded = key.casefold() if isinstance(key, str) else None
            if folded in CREDENTIAL_KEYS:
                if item is not None and not (
                    isinstance(item, str) and item.startswith("<redacted")
                ):
                    findings.append(f"{child}: credential key {key} is not redacted")
                continue
            if folded in PERSONAL_KEYS and item not in (None, REDACTED):
                findings.append(f"{child}: personal key {key} is not redacted")
                continue
            if folded in VERSION_KEYS and isinstance(item, str):
                findings.extend(f for f in scan_for_leaks(item, child) if "IPv4" not in f)
                continue
            findings.extend(scan_for_leaks(item, child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            findings.extend(scan_for_leaks(item, f"{path}[{index}]"))
    elif isinstance(value, str):
        if _IPV4.search(value):
            findings.append(f"{path}: looks like an IPv4 address")
        if _MAC.search(value):
            findings.append(f"{path}: looks like a MAC address")
        if _EMAIL.search(value):
            findings.append(f"{path}: looks like an email address")
    return findings
