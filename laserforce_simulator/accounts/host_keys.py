"""IMPORT-13: Host keys, which let a game server send matches for an Account.

``Authorization: HostKey <key>``. A login lasts minutes and belongs to a person; a
game server needs one that lasts until it is taken back. Only a view that names
``HostKeyAuthentication`` accepts one, so a leaked key can add matches and
nothing else.
"""

from __future__ import annotations

import hashlib
import secrets

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from .models import HostKey, User

SCHEME = "HostKey"


def create_host_key(user: User, name: str) -> str:
    """Make ``user`` a key called ``name`` and return it, the only time it is seen."""
    key = secrets.token_urlsafe(32)
    HostKey.objects.create(user=user, name=name, digest=_digest(key))
    return key


def _digest(key: str) -> str:
    # The key is 256 random bits, so it needs no salt or slow hash.
    return hashlib.sha256(key.encode()).hexdigest()


class HostKeyAuthentication(BaseAuthentication):
    """The Account whose Host key the request carries."""

    def authenticate(self, request: Request) -> tuple[User, HostKey] | None:
        scheme, _, key = (
            get_authorization_header(request).decode("latin-1").partition(" ")
        )
        if scheme.lower() != SCHEME.lower():
            return None
        found = (
            HostKey.objects.select_related("user")
            .filter(digest=_digest(key.strip()), user__is_active=True)
            .first()
        )
        if found is None:
            raise AuthenticationFailed("This host key does not work.")
        return found.user, found

    def authenticate_header(self, request: Request) -> str:
        return SCHEME
