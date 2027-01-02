"""What a game sends: each field checked, and the first bad one named.

The rules are ``fps_sm5``'s ``net/lobby_listing.gd``. Its map, lobby mode, phase and
team size are bounded here, not looked up, so a newer game needs no newer site.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

#: The fields of a report that the list shows, in the order they are checked:
#: ``kind`` before ``hosted_by`` and ``max_players`` before ``players``, whose
#: rules read them.
LISTING_FIELDS = (
    "name",
    "kind",
    "hosted_by",
    "map",
    "max_players",
    "players",
    "lobby_mode",
    "phase",
    "build",
    "protocol",
)
_LAN = [
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
]
_KEY = re.compile(r"[0-9a-f]{32}")
_PRINTABLE = re.compile(r"[ -~]+")
#: What a host calls a player who gave no callsign, so no callsign may be it.
_UNNAMED = re.compile(r"player [0-9]+", re.IGNORECASE)


class Refused(Exception):
    """A call the site will not do: the ``error`` the game is told, and the status."""

    def __init__(self, key: str, status: int = 400) -> None:
        super().__init__(key)
        self.key = key
        self.status = status


@dataclass(frozen=True)
class Endpoint:
    """Where a game's UDP socket is."""

    address: str
    port: int

    def as_dict(self) -> dict[str, Any]:
        return {"address": self.address, "port": self.port}


def read_body(body: bytes, allowed: tuple[str, ...]) -> dict[str, Any]:
    """The JSON object in ``body``, which names no field outside ``allowed``."""

    def no_constant(_: str) -> None:
        raise ValueError

    try:
        fields = json.loads(body.decode("utf-8"), parse_constant=no_constant)
    except (ValueError, RecursionError):
        raise Refused("not_json") from None
    if not isinstance(fields, dict):
        raise Refused("not_an_object")
    if not set(fields) <= set(allowed):
        raise Refused("unknown_field")
    return fields


def read_listing(fields: dict[str, Any]) -> dict[str, Any]:
    """The ten listing fields of a report."""
    listing: dict[str, Any] = {}
    for name in LISTING_FIELDS:
        listing[name] = _RULES[name](name, fields.get(name), listing)
    return listing


def read_key(fields: dict[str, Any]) -> str:
    key = fields.get("key")
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise Refused("key")
    return key


def read_protocol(fields: dict[str, Any]) -> int:
    return _whole("protocol", fields.get("protocol"), 1, 65535)


def read_udp(fields: dict[str, Any]) -> Endpoint:
    """A public address. Not the sender's word: ``views`` matches it to the request."""
    return _endpoint("udp", fields.get("udp"), _is_public)


def read_lan(fields: dict[str, Any]) -> Endpoint | None:
    """The address inside the host's home, which a report may leave out."""
    if "lan" not in fields:
        return None
    return _endpoint("lan", fields["lan"], _is_lan)


def _is_public(address: ipaddress.IPv4Address) -> bool:
    return address.is_global and not address.is_multicast


def _is_lan(address: ipaddress.IPv4Address) -> bool:
    return any(address in net for net in _LAN)


def _endpoint(
    name: str, value: Any, allowed: Callable[[ipaddress.IPv4Address], bool]
) -> Endpoint:
    if not isinstance(value, dict) or set(value) != {"address", "port"}:
        raise Refused(name)
    if not isinstance(value["address"], str):
        raise Refused(name)
    try:
        address = ipaddress.IPv4Address(value["address"])
    except ValueError:
        raise Refused(name) from None
    if not allowed(address):
        raise Refused(name)
    return Endpoint(str(address), _whole(name, value["port"], 1, 65535))


def _whole(name: str, value: Any, low: int, high: int) -> int:
    # The game's JSON may write 4 as 4.0. True is an int to Python, not to us.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not low <= value <= high
    ):
        raise Refused(name)
    return value


def _text(name: str, value: Any, most: int) -> str:
    if (
        not isinstance(value, str)
        or len(value) > most
        or not _PRINTABLE.fullmatch(value)
    ):
        raise Refused(name)
    return value


def _kind(name: str, value: Any, _: dict[str, Any]) -> str:
    if value not in ("dedicated", "listen"):
        raise Refused(name)
    return str(value)


def _hosted_by(name: str, value: Any, listing: dict[str, Any]) -> str:
    if listing["kind"] == "dedicated":
        if value != "":
            raise Refused(name)
        return ""
    callsign = _text(name, value, 16)
    if callsign.strip(" ") != callsign or _UNNAMED.fullmatch(callsign):
        raise Refused(name)
    return callsign


_RULES: dict[str, Callable[[str, Any, dict[str, Any]], Any]] = {
    "name": lambda name, value, _: _text(name, value, 64),
    "kind": _kind,
    "hosted_by": _hosted_by,
    "map": lambda name, value, _: _text(name, value, 32),
    "max_players": lambda name, value, _: _whole(name, value, 1, 99),
    "players": lambda name, value, so_far: _whole(
        name, value, 0, so_far["max_players"]
    ),
    "lobby_mode": lambda name, value, _: _text(name, value, 32),
    "phase": lambda name, value, _: _text(name, value, 32),
    "build": lambda name, value, _: _text(name, value, 32),
    "protocol": lambda name, value, _: _whole(name, value, 1, 65535),
}
