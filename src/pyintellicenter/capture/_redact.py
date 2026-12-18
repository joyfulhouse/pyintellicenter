"""Redaction applied to everything before it reaches a transcript."""

from __future__ import annotations

import ipaddress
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
# Candidates only; each match is validated with ``ipaddress`` before use.
_IPV6 = re.compile(
    r"(?<![0-9A-Za-z:.%])(?:[0-9A-Fa-f]{0,4}:){2,7}"
    r"(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9A-Fa-f]{0,4})(?:%[\w.-]+)?"
)
_MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
# 12 hex digits with at least one digit and one letter, not part of a UUID.
_BARE_MAC = re.compile(
    r"(?<![0-9A-Fa-f-])(?=[0-9A-Fa-f]{0,11}[A-Fa-f])(?=[0-9A-Fa-f]{0,11}\d)"
    r"[0-9A-Fa-f]{12}(?![0-9A-Fa-f-])"
)
# The lookbehind makes matching linear: a local part only starts at a run start.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _ipv6(candidate: str) -> ipaddress.IPv6Address | None:
    address = candidate.split("%", 1)[0]
    if address.count(":") < 2 or "::" not in address and address.count(":") != 7:
        return None
    try:
        return ipaddress.IPv6Address(address)
    except ValueError:
        return None


def _mac_key(value: str) -> str:
    digits = re.sub(r"[^0-9a-f]", "", value.lower())
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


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
        self._pseudonymize_names = pseudonymize_names
        self._tables: dict[str, dict[str, str]] = {}
        self._host_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        self._host_name: re.Pattern[str] | None = None
        self.set_host(host)

    def set_host(self, host: str | None) -> None:
        """Set the panel address that becomes ``<host>``.

        IP hosts (with or without an IPv6 ``%scope``) are matched as addresses.
        Hostnames are replaced only when they contain a dot, on label
        boundaries; a single-label name such as ``pool`` is left alone so that
        equipment names are not corrupted.
        """
        self._host_ip = None
        self._host_name = None
        if not host:
            return
        try:
            self._host_ip = ipaddress.ip_address(host.split("%", 1)[0])
        except ValueError:
            if "." in host:
                self._host_name = re.compile(
                    rf"(?<![\w.-]){re.escape(host)}(?![\w-])", re.IGNORECASE
                )

    def _pseudonym(self, kind: str, value: str) -> str:
        table = self._tables.setdefault(kind, {})
        if value not in table:
            table[value] = f"<{kind}-{len(table) + 1}>"
        return table[value]

    def unit_name(self, name: str) -> str:
        """Pseudonymise an mDNS unit name (these often embed the MAC)."""
        return self._pseudonym("unit", name)

    def _ip4(self, match: re.Match[str]) -> str:
        address = ipaddress.IPv4Address(match.group(0))
        if address == self._host_ip:
            return "<host>"
        return self._pseudonym("ip", str(address))

    def _ip6(self, match: re.Match[str]) -> str:
        address = _ipv6(match.group(0))
        if address is None:
            return match.group(0)
        if address == self._host_ip or (
            address.ipv4_mapped is not None and address.ipv4_mapped == self._host_ip
        ):
            return "<host>"
        return self._pseudonym("ip6", str(address))

    def text(self, value: str, *, addresses: bool = True) -> str:
        """Redact network and contact identifiers inside a string."""
        if self._host_name is not None:
            value = self._host_name.sub("<host>", value)
        value = _MAC.sub(lambda m: self._pseudonym("mac", _mac_key(m.group(0))), value)
        value = _BARE_MAC.sub(lambda m: self._pseudonym("mac", _mac_key(m.group(0))), value)
        value = _EMAIL.sub(lambda m: self._pseudonym("email", m.group(0).lower()), value)
        if not addresses:
            return value
        value = _IPV6.sub(self._ip6, value)
        return _IPV4.sub(self._ip4, value)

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


def _is_system(value: Mapping[Any, Any]) -> bool:
    objnam = value.get("objnam")
    objtyp = value.get("OBJTYP")
    return (isinstance(objnam, str) and objnam in SYSTEM_OBJNAMS) or (
        isinstance(objtyp, str) and objtyp in SYSTEM_TYPES
    )


def scan_for_leaks(value: Any, path: str = "$", *, _system: bool = False) -> list[str]:
    """Return human-readable findings for values that look unredacted."""
    findings: list[str] = []
    if isinstance(value, Mapping):
        system = _system or _is_system(value)
        for key, item in value.items():
            child = f"{path}.{key}"
            folded = key.casefold() if isinstance(key, str) else None
            if folded in CREDENTIAL_KEYS:
                if item is not None and not (
                    isinstance(item, str) and item.startswith("<redacted")
                ):
                    findings.append(f"{child}: credential key {key} is not redacted")
                continue
            personal = folded in PERSONAL_KEYS or (system and folded in SYSTEM_PERSONAL_KEYS)
            if personal and item not in (None, REDACTED):
                findings.append(f"{child}: personal key {key} is not redacted")
                continue
            if folded in VERSION_KEYS and isinstance(item, str):
                findings.extend(f for f in scan_for_leaks(item, child) if "IPv4" not in f)
                continue
            findings.extend(scan_for_leaks(item, child, _system=system and folded == "params"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            findings.extend(scan_for_leaks(item, f"{path}[{index}]", _system=_system))
    elif isinstance(value, str):
        if _IPV4.search(value):
            findings.append(f"{path}: looks like an IPv4 address")
        if any(_ipv6(m.group(0)) for m in _IPV6.finditer(value)):
            findings.append(f"{path}: looks like an IPv6 address")
        if _MAC.search(value) or _BARE_MAC.search(value):
            findings.append(f"{path}: looks like a MAC address")
        if _EMAIL.search(value):
            findings.append(f"{path}: looks like an email address")
    return findings
