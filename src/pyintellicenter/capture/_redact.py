"""Redaction applied to everything before it reaches a transcript."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterator, Mapping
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

#: PERMIT objects are panel users, so their ``SNAME`` can be a person's name.
USER_TYPE = "PERMIT"

#: Version strings are kept verbatim (no IPv4 substitution), see #106.
VERSION_KEYS = frozenset({"ver"})

_QUAD = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}"
_IPV4 = re.compile(rf"(?<!\d)(?<!\d\.){_QUAD}(?!\d|\.\d)")
_IPV4_ANYWHERE = re.compile(_QUAD)
# A run of address characters. ``_find_ipv6`` looks for addresses inside it,
# because text such as ``addr:fd00::1:6681:`` joins them to other words.
_IPV6_RUN = re.compile(r"[0-9A-Fa-f:.]{2,}")
_IPV6_SCOPE = re.compile(r"%[\w.-]+")
_IPV6_MAX_LENGTH = 45
_MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
# 12 hex digits with at least one digit and one letter, not part of a UUID.
_BARE_MAC = re.compile(
    r"(?<![0-9A-Fa-f-])(?=[0-9A-Fa-f]{0,11}[A-Fa-f])(?=[0-9A-Fa-f]{0,11}\d)"
    r"[0-9A-Fa-f]{12}(?![0-9A-Fa-f-])"
)
# The lookbehind makes matching linear: a local part only starts at a run start.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _ipv6(address: str) -> ipaddress.IPv6Address | None:
    if address.count(":") < 2 or "::" not in address and address.count(":") != 7:
        return None
    try:
        return ipaddress.IPv6Address(address)
    except ValueError:
        return None


def _find_ipv6(value: str) -> Iterator[tuple[int, int, ipaddress.IPv6Address]]:
    """Yield ``(start, end, address)`` for the IPv6 addresses inside ``value``.

    The longest valid address wins at each start, so a trailing ``:port:`` or
    glued word is left over or absorbed but never hides the address. An address never starts
    or ends inside an IPv4 address, which would hide the rest of it from
    ``_IPV4``. Work per character is bounded by the maximum address length.
    """
    inside_ipv4 = {
        position
        for match in _IPV4_ANYWHERE.finditer(value)
        for position in range(match.start() + 1, match.end())
    }
    for run in _IPV6_RUN.finditer(value):
        text = run.group(0)
        if text.count(":") < 2:
            continue
        offset = run.start()
        previous = value[offset - 1] if offset else ""
        after_word = previous == "%" or (previous.isascii() and previous.isalnum())
        start = previous_end = 0
        while start < len(text):
            if start == 0:
                boundary = not after_word
            else:
                boundary = start == previous_end or text[start - 1] in ":."
            found = None
            if boundary and offset + start not in inside_ipv4:
                for end in range(min(len(text), start + _IPV6_MAX_LENGTH), start + 1, -1):
                    if offset + end in inside_ipv4:
                        continue
                    if (address := _ipv6(text[start:end])) is not None:
                        found = (end, address)
                        break
            if found is None:
                start += 1
                continue
            end, address = found
            stop = offset + end
            if end == len(text) and (scope := _IPV6_SCOPE.match(value, stop)):
                stop = scope.end()
            yield offset + start, stop, address
            start = previous_end = end


def _mac_key(value: str) -> str:
    digits = re.sub(r"[^0-9a-f]", "", value.lower())
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


REDACTED = "<redacted>"

# Ordinary text settles in two passes. The cap bounds the work on crafted text.
_MAX_PASSES = 8


def _credential_marker(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return "<redacted:empty>" if value == "" else "<redacted:present>"
    return f"<redacted:{type(value).__name__}>"


class Redactor:
    """Return redacted copies of protocol frames; inputs are never mutated.

    Pseudonyms (``<ip-1>``, ``<mac-1>``, ``<email-1>``, ``<unit-1>``,
    ``<user-1>`` for the names of PERMIT objects, optionally ``<name-1>``) are stable within one instance, so related
    messages in a transcript stay correlated without exposing the value.
    Equipment object names (``objnam``) are kept: they are panel-assigned
    identifiers such as ``C0002`` and are needed to correlate evidence.
    """

    def __init__(self, host: str | None = None, *, pseudonymize_names: bool = False) -> None:
        self._pseudonymize_names = pseudonymize_names
        self._tables: dict[str, dict[str, str]] = {}
        self._host_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        self._host_name: re.Pattern[str] | None = None
        self._user_objnams: set[str] = set()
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
            if self._host_ip.version == 6:
                # ``<host>:<port>`` without brackets also parses as one longer
                # address, so replace the literal host before looking for others.
                spellings = {host.split("%", 1)[0], str(self._host_ip)}
                literal = "|".join(re.escape(s) for s in sorted(spellings, key=len, reverse=True))
                self._host_name = re.compile(
                    rf"(?<![0-9A-Za-z:.])(?:{literal})(?:%[\w.-]+?)?"
                    r"(?=:\d{1,5}(?![0-9A-Za-z:.])|:\d{1,5}:(?![0-9A-Za-z:.])"
                    r"|[:.]?(?![0-9A-Za-z:.%-]))",
                    re.IGNORECASE,
                )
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
        try:
            address = ipaddress.IPv4Address(match.group(0))
        except ValueError:  # for example leading zeros: 01.02.03.04
            return self._pseudonym("ip", match.group(0))
        if address == self._host_ip:
            return "<host>"
        return self._pseudonym("ip", str(address))

    def _ip6(self, address: ipaddress.IPv6Address) -> str:
        if address == self._host_ip or (
            address.ipv4_mapped is not None and address.ipv4_mapped == self._host_ip
        ):
            return "<host>"
        return self._pseudonym("ip6", str(address))

    def text(self, value: str, *, addresses: bool = True) -> str:
        """Redact network and contact identifiers inside a string.

        Repeats until nothing changes, because replacing one identifier can
        expose another that was joined to it. The result therefore always
        passes the same patterns in :func:`scan_for_leaks`. Text that is still
        changing after ``_MAX_PASSES`` is replaced as a whole.
        """
        for _ in range(_MAX_PASSES):
            redacted = self._text(value, addresses=addresses)
            if redacted == value:
                return value
            value = redacted
        return REDACTED

    def _text(self, value: str, *, addresses: bool) -> str:
        if self._host_name is not None:
            value = self._host_name.sub("<host>", value)
        if addresses:
            # Before MACs: six groups of a full IPv6 address can look like one.
            parts: list[str] = []
            position = 0
            for start, end, address in _find_ipv6(value):
                parts += (value[position:start], self._ip6(address))
                position = end
            value = "".join((*parts, value[position:]))
        value = _MAC.sub(lambda m: self._pseudonym("mac", _mac_key(m.group(0))), value)
        value = _BARE_MAC.sub(lambda m: self._pseudonym("mac", _mac_key(m.group(0))), value)
        value = _EMAIL.sub(lambda m: self._pseudonym("email", m.group(0).lower()), value)
        return _IPV4.sub(self._ip4, value) if addresses else value

    def redact(self, value: Any) -> Any:
        """Return a redacted deep copy of ``value``."""
        # First, so that an entry without OBJTYP is recognised wherever it is.
        self._user_objnams |= find_user_objnams(value)
        return self._redact(value)

    def _redact(self, value: Any, *, _system: bool = False, _user: bool = False) -> Any:
        if isinstance(value, Mapping):
            user = _user or _is_user(value, self._user_objnams)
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
                elif folded == "sname" and isinstance(item, str) and user:
                    out[key] = self._pseudonym("user", item) if item else item
                elif folded == "sname" and isinstance(item, str) and self._pseudonymize_names:
                    out[key] = self._pseudonym("name", item)
                elif folded in VERSION_KEYS and isinstance(item, str):
                    # Dotted firmware versions can look like IPv4 addresses.
                    out[key] = self.text(item, addresses=False)
                else:
                    nested = folded == "params"
                    out[key] = self._redact(item, _system=system and nested, _user=user and nested)
            return out
        if isinstance(value, list):
            return [self._redact(item, _system=_system, _user=_user) for item in value]
        if isinstance(value, tuple):
            return [self._redact(item, _system=_system, _user=_user) for item in value]
        if isinstance(value, str):
            return self.text(value)
        return value


def _is_system(value: Mapping[Any, Any]) -> bool:
    objnam = value.get("objnam")
    objtyp = value.get("OBJTYP")
    return (isinstance(objnam, str) and objnam in SYSTEM_OBJNAMS) or (
        isinstance(objtyp, str) and objtyp in SYSTEM_TYPES
    )


def _user_objnams(value: Mapping[Any, Any]) -> set[str]:
    """Return the objnam of a PERMIT entry, given the entry or its params."""
    objnam = value.get("objnam")
    params = value.get("params")
    typed = value.get("OBJTYP") == USER_TYPE or (
        isinstance(params, Mapping) and params.get("OBJTYP") == USER_TYPE
    )
    return {objnam} if typed and isinstance(objnam, str) else set()


def _is_user(value: Mapping[Any, Any], user_objnams: set[str]) -> bool:
    objnam = value.get("objnam")
    return value.get("OBJTYP") == USER_TYPE or (isinstance(objnam, str) and objnam in user_objnams)


def find_user_objnams(value: Any) -> set[str]:
    """Return the objnams of every PERMIT object anywhere in ``value``."""
    if isinstance(value, Mapping):
        found = _user_objnams(value)
        return found.union(*(find_user_objnams(item) for item in value.values()))
    if isinstance(value, list | tuple):
        return set().union(*(find_user_objnams(item) for item in value))
    return set()


def scan_for_leaks(
    value: Any,
    path: str = "$",
    *,
    user_objnams: set[str] | None = None,
    _system: bool = False,
    _user: bool = False,
) -> list[str]:
    """Return human-readable findings for values that look unredacted.

    ``user_objnams`` names PERMIT objects known from elsewhere in the
    transcript; those inside ``value`` are always found.
    """
    if user_objnams is None:
        user_objnams = find_user_objnams(value)
    findings: list[str] = []
    if isinstance(value, Mapping):
        system = _system or _is_system(value)
        user = _user or _is_user(value, user_objnams)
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
            if (
                user
                and folded == "sname"
                and isinstance(item, str)
                and item
                and not item.startswith(("<user-", "<name-"))
            ):
                findings.append(f"{child}: user name is not redacted")
                continue
            if folded in VERSION_KEYS and isinstance(item, str):
                findings.extend(f for f in scan_for_leaks(item, child) if "IPv4" not in f)
                continue
            nested = folded == "params"
            findings.extend(
                scan_for_leaks(
                    item,
                    child,
                    user_objnams=user_objnams,
                    _system=system and nested,
                    _user=user and nested,
                )
            )
    elif isinstance(value, list):
        for index, item in enumerate(value):
            findings.extend(
                scan_for_leaks(
                    item,
                    f"{path}[{index}]",
                    user_objnams=user_objnams,
                    _system=_system,
                    _user=_user,
                )
            )
    elif isinstance(value, str):
        if _IPV4.search(value):
            findings.append(f"{path}: looks like an IPv4 address")
        if next(_find_ipv6(value), None) is not None:
            findings.append(f"{path}: looks like an IPv6 address")
        if _MAC.search(value) or _BARE_MAC.search(value):
            findings.append(f"{path}: looks like a MAC address")
        if _EMAIL.search(value):
            findings.append(f"{path}: looks like an email address")
    return findings
