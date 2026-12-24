"""UX-03b (ADR-0052) - Steam, through OpenID 2.0.

Steam has no client id or secret: ``STEAM_LINKING`` switches it on. The
callback's assertion is checked locally (mode, endpoint, the exact return URL
with its ``state``, a signed list covering every field we trust, claimed id),
then confirmed by Steam itself with ``check_authentication``. The uid is
the SteamID64; the display name is the persona name when
``STEAM_WEB_API_KEY`` is set, otherwise the SteamID64.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import parse_qs, urlencode, urlsplit

from django.conf import settings

from . import network
from .base import (
    CANCELLED,
    DISPLAY_NAME_MAX,
    PROVIDER_FAILED,
    ProviderError,
    ProviderIdentity,
)

LOGIN_URL = "https://steamcommunity.com/openid/login"
SUMMARIES_URL = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/"
# The SteamID64 is the claimed id's last 17 digits; nothing else is accepted.
CLAIMED_ID = re.compile(r"https://steamcommunity\.com/openid/id/(\d{17})")
OPENID_NS = "http://specs.openid.net/auth/2.0"
IDENTIFIER_SELECT = "http://specs.openid.net/auth/2.0/identifier_select"
# Fields Steam's signature must cover; ``check_authentication`` only vouches
# for the signed ones, so an unsigned claimed id or return URL is refused.
REQUIRED_SIGNED = frozenset(
    {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"}
)


def _returns_to(return_to: str, redirect_uri: str) -> bool:
    """``return_to`` is exactly ``redirect_uri`` plus a query carrying
    ``state``, as ``authorization_url`` sent it."""
    base, _sep, query = return_to.partition("?")
    return base == redirect_uri and "state" in parse_qs(query)


def _persona_name(steam_id: str) -> str:
    """The persona name from ``GetPlayerSummaries`` when ``STEAM_WEB_API_KEY``
    is set; the SteamID64 without a key or on any failure (never an error)."""
    key = settings.STEAM_WEB_API_KEY
    if not key:
        return steam_id
    url = f"{SUMMARIES_URL}?{urlencode({'key': key, 'steamids': steam_id})}"
    try:
        reply = network.http_json("GET", url, headers={"Accept": "application/json"})
        name = reply["response"]["players"][0]["personaname"]
    except (OSError, ValueError, LookupError, TypeError):
        return steam_id
    return name if isinstance(name, str) and name else steam_id


class SteamProvider:
    id = "steam"
    name = "Steam"

    def is_configured(self) -> bool:
        return bool(settings.STEAM_LINKING)

    def authorization_url(self, state: str, redirect_uri: str) -> str:
        """Steam's login, coming back to ``redirect_uri`` with ``state`` in
        its query (Steam echoes the query of ``openid.return_to``)."""
        parts = urlsplit(redirect_uri)
        query = urlencode(
            {
                "openid.ns": OPENID_NS,
                "openid.mode": "checkid_setup",
                "openid.claimed_id": IDENTIFIER_SELECT,
                "openid.identity": IDENTIFIER_SELECT,
                "openid.realm": f"{parts.scheme}://{parts.netloc}/",
                "openid.return_to": f"{redirect_uri}?{urlencode({'state': state})}",
            }
        )
        return f"{LOGIN_URL}?{query}"

    def fetch_identity(
        self, params: Mapping[str, str], redirect_uri: str
    ) -> ProviderIdentity:
        """The SteamID64 behind the callback's ``openid.*`` assertion.

        ``openid.mode=cancel`` is ``cancelled``. Anything else must be an
        ``id_res`` from Steam's endpoint, returning to our callback, for a
        Steam claimed id, that Steam then confirms; otherwise ``provider``.
        """
        mode = params.get("openid.mode")
        if mode == "cancel":
            raise ProviderError(CANCELLED)
        claimed = CLAIMED_ID.fullmatch(params.get("openid.claimed_id", ""))
        signed = set(params.get("openid.signed", "").split(","))
        if (
            mode != "id_res"
            or params.get("openid.op_endpoint") != LOGIN_URL
            or not _returns_to(params.get("openid.return_to", ""), redirect_uri)
            or not REQUIRED_SIGNED <= signed
            or claimed is None
        ):
            raise ProviderError(PROVIDER_FAILED)
        uid = claimed.group(1)
        echo = {
            key: value for key, value in params.items() if key.startswith("openid.")
        }
        echo["openid.mode"] = "check_authentication"
        try:
            verdict = network.http_json("POST", LOGIN_URL, data=echo)
        except (OSError, ValueError) as failure:
            raise ProviderError(PROVIDER_FAILED) from failure
        if verdict.get("is_valid") != "true":
            raise ProviderError(PROVIDER_FAILED)
        return ProviderIdentity(
            provider=self.id,
            uid=uid,
            display_name=_persona_name(uid)[:DISPLAY_NAME_MAX],
            email=None,
        )


PROVIDER = SteamProvider()
