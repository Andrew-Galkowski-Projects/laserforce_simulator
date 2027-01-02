"""The lobbies players are hosting, in this process's memory only.

``now`` is passed in, in seconds of any steady clock. Everything here expires by
itself, and nothing is logged or saved, as it holds players' home addresses.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from .fields import Endpoint, Refused
from .introduce import introduce

#: A lobby not reported again is gone after this long.
LOBBY_LIFE = 30.0
#: The game leaves 2 s between two reports; the rest allows for a slow network.
REPORT_GAP = 1.5
LOBBIES_PER_ADDRESS = 4
LOBBIES_IN_ALL = 200
#: How long a joiner waits for the host to ask.
JOINER_LIFE = 15.0
JOINERS_WAITING = 24
#: How long a lobby staff took down stays down.
DOWN_LIFE = 24 * 3600.0
#: (how many, in how many seconds)
NEW_LOBBIES = (8, 2.0)
JOINS = (10, 60.0)
READS = (60, 60.0)
ASKS = (120, 60.0)


class Window:
    """Counts what each caller did lately, and refuses one that did too much."""

    def __init__(self, limit: tuple[int, float]) -> None:
        self._most, self._seconds = limit
        self._times: dict[str, deque[float]] = {}

    def take(self, who: str, now: float) -> None:
        times = self._times.setdefault(who, deque())
        while times and now - times[0] >= self._seconds:
            times.popleft()
        if len(times) >= self._most:
            raise Refused("too_fast", 429)
        times.append(now)

    def forget(self, now: float) -> None:
        old = [
            who
            for who, times in self._times.items()
            if not times or now - times[-1] >= self._seconds
        ]
        for who in old:
            del self._times[who]

    def __len__(self) -> int:
        return len(self._times)


@dataclass
class Joiner:
    id: str
    udp: Endpoint
    told_host: dict[str, Any]
    asked: float


@dataclass
class Lobby:
    id: str
    sender: str
    listing: dict[str, Any]
    udp: Endpoint
    lan: Endpoint | None
    reported: float
    joiners: list[Joiner] = field(default_factory=list)


def _digest(key: str) -> str:
    # A host's key is never kept, only this.
    return hashlib.sha256(key.encode()).hexdigest()


class Board:
    """One lock around it all: no method waits for anything."""

    def __init__(self) -> None:
        self._lock = Lock()
        #: By the digest of the host's key, oldest first.
        self._lobbies: dict[str, Lobby] = {}
        #: When each key last reported, kept a moment after its lobby is removed.
        self._reported: dict[str, float] = {}
        #: When staff took each of these keys' lobbies down.
        self._taken_down: dict[str, float] = {}
        self._new = Window(NEW_LOBBIES)
        self._joins = Window(JOINS)
        self._reads = Window(READS)
        self._asks = Window(ASKS)
        self._cleaned = 0.0
        #: Requests whose ``udp`` was not the address they came from.
        self.mismatches = 0

    def report(
        self,
        now: float,
        sender: str,
        key: str,
        listing: dict[str, Any],
        udp: Endpoint,
        lan: Endpoint | None,
    ) -> str:
        """List a lobby, or update the one this key listed. Returns its id."""
        digest = _digest(key)
        with self._lock:
            self._expire(now)
            if digest in self._taken_down:
                raise Refused("blocked", 403)
            if now - self._reported.get(digest, -LOBBY_LIFE) < REPORT_GAP:
                raise Refused("too_fast", 429)
            lobby = self._lobbies.get(digest)
            others = sum(
                1
                for other in self._lobbies.values()
                if other.sender == sender and other is not lobby
            )
            if others >= LOBBIES_PER_ADDRESS:
                raise Refused("too_many_from_address", 429)
            if lobby is None:
                if len(self._lobbies) >= LOBBIES_IN_ALL:
                    raise Refused("full", 429)
                self._new.take(sender, now)
                lobby = Lobby(secrets.token_urlsafe(16), sender, listing, udp, lan, now)
                self._lobbies[digest] = lobby
            lobby.sender, lobby.listing, lobby.reported = sender, listing, now
            lobby.udp, lobby.lan = udp, lan
            self._reported[digest] = now
            return lobby.id

    def read(self, now: float, sender: str) -> list[dict[str, Any]]:
        """The list, for a player's game."""
        with self._lock:
            self._expire(now)
            self._reads.take(sender, now)
        return self.listed(now)

    def listed(self, now: float) -> list[dict[str, Any]]:
        """Every lobby, oldest first: its id and listing, never an address."""
        with self._lock:
            self._expire(now)
            return [{"id": lob.id, **lob.listing} for lob in self._lobbies.values()]

    def join(
        self, now: float, sender: str, lobby_id: str, protocol: int, udp: Endpoint
    ) -> dict[str, Any]:
        """Queue a joiner for the host, and say where the host is."""
        with self._lock:
            self._expire(now)
            self._joins.take(sender, now)
            lobby = self._lobbies[self._find(lobby_id)]
            # Two versions cannot play together, so neither is told where the other is.
            if protocol != lobby.listing["protocol"]:
                raise Refused("protocol")
            told = introduce(lobby.udp, lobby.lan, udp)
            waiting = [joiner for joiner in lobby.joiners if joiner.udp == udp]
            if waiting:
                joiner = waiting[0]
                joiner.asked, joiner.told_host = now, told.for_host
            else:
                if len(lobby.joiners) >= JOINERS_WAITING:
                    raise Refused("full", 429)
                joiner = Joiner(secrets.token_urlsafe(16), udp, told.for_host, now)
                lobby.joiners.append(joiner)
            return {"join": joiner.id, **told.for_joiner}

    def joins(self, now: float, key: str) -> list[dict[str, Any]]:
        """Who is coming, each told to the host once."""
        digest = _digest(key)
        with self._lock:
            self._expire(now)
            lobby = self._lobbies.get(digest)
            if lobby is None:
                raise Refused("not_listed", 404)
            self._asks.take(digest, now)
            joiners, lobby.joiners = lobby.joiners, []
            return [{"join": joiner.id, **joiner.told_host} for joiner in joiners]

    def remove(self, now: float, key: str) -> None:
        with self._lock:
            self._expire(now)
            if self._lobbies.pop(_digest(key), None) is None:
                raise Refused("not_listed", 404)

    def take_down(self, now: float, lobby_id: str) -> Lobby:
        """Remove a lobby by its id, for staff."""
        with self._lock:
            self._expire(now)
            digest = self._find(lobby_id)
            # Its game goes on reporting, so the key must not list it again.
            self._taken_down[digest] = now
            return self._lobbies.pop(digest)

    def clear_address(self, address: str) -> None:
        """Remove every lobby hosted at ``address``."""
        with self._lock:
            self._lobbies = {
                digest: lobby
                for digest, lobby in self._lobbies.items()
                if lobby.udp.address != address
            }

    def mismatch(self) -> None:
        with self._lock:
            self.mismatches += 1

    def remembered(self) -> int:
        """How many callers the limits remember."""
        return sum(map(len, (self._new, self._joins, self._reads, self._asks)))

    def _find(self, lobby_id: str) -> str:
        for digest, lobby in self._lobbies.items():
            if lobby.id == lobby_id:
                return digest
        raise Refused("not_listed", 404)

    def _expire(self, now: float) -> None:
        self._lobbies = {
            digest: lobby
            for digest, lobby in self._lobbies.items()
            if now - lobby.reported < LOBBY_LIFE
        }
        for lobby in self._lobbies.values():
            lobby.joiners = [
                joiner for joiner in lobby.joiners if now - joiner.asked < JOINER_LIFE
            ]
        if now - self._cleaned < LOBBY_LIFE:
            return
        self._cleaned = now
        self._reported = {
            digest: at for digest, at in self._reported.items() if now - at < REPORT_GAP
        }
        self._taken_down = {
            digest: at
            for digest, at in self._taken_down.items()
            if now - at < DOWN_LIFE
        }
        for window in (self._new, self._joins, self._reads, self._asks):
            window.forget(now)
