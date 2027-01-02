"""The blocked addresses, read from the database every few seconds, not every call."""

from __future__ import annotations

from django.db import DatabaseError
from django.utils.crypto import salted_hmac

from .models import LobbyBlock

#: How long a block deleted in the Admin still holds.
REFRESH = 10.0


def _digest(address: str) -> str:
    # There are few enough IPv4 addresses to try them all, so a plain hash hides none.
    return salted_hmac("lobbies.block", address, algorithm="sha256").hexdigest()


def _stored() -> set[str]:
    return set(LobbyBlock.objects.values_list("digest", flat=True))


class BlockList:
    def __init__(self) -> None:
        self._digests: set[str] = set()
        self._read_at: float | None = None

    def holds(self, now: float, address: str) -> bool:
        if self._read_at is None or now - self._read_at >= REFRESH:
            self._read_at = now
            try:
                self._digests = _stored()
            except DatabaseError:
                pass  # The last ones read still hold.
        return _digest(address) in self._digests

    def add(self, address: str, name: str, hosted_by: str) -> None:
        digest = _digest(address)
        LobbyBlock.objects.get_or_create(
            digest=digest, defaults={"name": name, "hosted_by": hosted_by}
        )
        self._digests = self._digests | {digest}
