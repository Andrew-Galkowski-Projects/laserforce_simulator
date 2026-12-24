"""UX-03 (ADR-0052, decision 7) - binding a provider round trip to the browser
that started it.

The start endpoint signs a ``state`` of ``{provider, purpose, user, nonce}``
(10 minutes) and puts ``<purpose>.<nonce>`` in the httpOnly ``oauth_nonce``
cookie (#647: the purpose part picks the landing screen when the state cannot
be trusted). The callback accepts the state only when its signature is good and
fresh, its provider is the path's, and the cookie holds its nonce. A link
started in one browser therefore cannot be finished in another: someone who
sends a victim their own start URL gets nothing.
"""

from __future__ import annotations

import secrets
from typing import Any, TypedDict

from django.conf import settings
from django.core import signing
from django.http.response import HttpResponseBase

STATE_SALT = "accounts.oauth.state"
STATE_MAX_AGE = 600
NONCE_COOKIE = "oauth_nonce"
OAUTH_COOKIE_PATH = "/api/accounts/oauth/"
PURPOSE_LINK = "link"
PURPOSE_SIGNIN = "signin"


class FlowState(TypedDict):
    provider: str
    purpose: str
    user: int | None
    nonce: str


class FlowExpired(Exception):
    """The state or the nonce cookie failed a check (the SPA's ``expired``)."""


def new_flow(provider: str, purpose: str, user_id: int | None) -> tuple[str, str]:
    """A fresh ``(signed state, nonce)`` pair."""
    nonce = secrets.token_urlsafe(32)
    state: FlowState = {
        "provider": provider,
        "purpose": purpose,
        "user": user_id,
        "nonce": nonce,
    }
    return signing.dumps(state, salt=STATE_SALT), nonce


def read_state(token: str | None, provider: str, nonce: str | None) -> FlowState:
    """The state behind ``token``; raises ``FlowExpired`` unless every check holds."""
    if not token or not nonce:
        raise FlowExpired
    try:
        state: Any = signing.loads(token, salt=STATE_SALT, max_age=STATE_MAX_AGE)
    except signing.BadSignature as error:  # SignatureExpired is a subclass
        raise FlowExpired from error
    if not isinstance(state, dict) or state.get("provider") != provider:
        raise FlowExpired
    expected = state.get("nonce")
    if not isinstance(expected, str) or not secrets.compare_digest(expected, nonce):
        raise FlowExpired
    return state  # type: ignore[return-value]


def split_nonce_cookie(raw: str | None) -> tuple[str | None, str | None]:
    """``(purpose hint, nonce)`` from the cookie's ``<purpose>.<nonce>``.

    Both are ``None`` for no cookie or one with no dot. The hint is unsigned:
    the callback only compares it with ``link`` to pick which of the two fixed
    landing paths an untrusted state goes to. The nonce is what ``read_state``
    checks. A nonce never holds a dot (``token_urlsafe``).
    """
    if not raw or "." not in raw:
        return None, None
    hint, nonce = raw.split(".", 1)
    return hint, (nonce or None)


def _secure() -> bool:
    # The refresh cookie's rule (accounts/token_api_views.py).
    return bool(settings.REFRESH_COOKIE_SECURE and not settings.DEBUG)


def set_nonce_cookie(response: HttpResponseBase, purpose: str, nonce: str) -> None:
    response.set_cookie(
        NONCE_COOKIE,
        f"{purpose}.{nonce}",
        max_age=STATE_MAX_AGE,
        path=OAUTH_COOKIE_PATH,
        secure=_secure(),
        httponly=True,
        samesite="Lax",
    )


def delete_nonce_cookie(response: HttpResponseBase) -> None:
    response.delete_cookie(NONCE_COOKIE, path=OAUTH_COOKIE_PATH, samesite="Lax")
