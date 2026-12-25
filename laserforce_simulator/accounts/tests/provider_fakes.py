"""UX-03 test kit: fake provider credentials and a recording ``http_json``.

``FakeNetwork`` replaces ``accounts.providers.network.http_json`` (the only
function that touches the network): it records each call and answers it from
canned replies keyed by ``(method, url)``. A reply that is an exception is
raised instead.
"""

from __future__ import annotations

import urllib.error
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.test import override_settings

from accounts.providers import network

DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_ME_URL = "https://discord.com/api/users/@me"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
STEAM_LOGIN_URL = "https://steamcommunity.com/openid/login"

FAKE_CREDENTIALS = {
    "DISCORD_CLIENT_ID": "test-discord-id",
    "DISCORD_CLIENT_SECRET": "test-discord-secret",
    "GOOGLE_CLIENT_ID": "test-google-id",
    "GOOGLE_CLIENT_SECRET": "test-google-secret",
}

# Every provider configured; the Hosted deploy.
with_providers = override_settings(DESKTOP_APP=False, **FAKE_CREDENTIALS)

DISCORD_USER = {
    "id": "80351110224678912",
    "username": "nelly",
    "global_name": "Nelly",
    "email": "nelly@example.com",
    "verified": True,
}
GOOGLE_USER = {
    "sub": "110169484474386276334",
    "name": "Gee Person",
    "email": "gee@example.com",
    "email_verified": True,
}


def http_error(url: str, code: int = 400) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "Bad Request", None, None)  # type: ignore[arg-type]


class FakeNetwork:
    def __init__(self, replies: dict[tuple[str, str], Any] | None = None) -> None:
        self.replies = dict(replies or {})
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {"method": method, "url": url, "data": data, "headers": headers or {}}
        )
        reply = self.replies[(method, url)]
        if isinstance(reply, BaseException):
            raise reply
        return reply

    @property
    def urls(self) -> list[tuple[str, str]]:
        return [(call["method"], call["url"]) for call in self.calls]


def discord_replies(user: dict[str, Any] | None = None) -> dict[tuple[str, str], Any]:
    return {
        ("POST", DISCORD_TOKEN_URL): {
            "access_token": "dc-token",
            "token_type": "Bearer",
        },
        ("GET", DISCORD_ME_URL): DISCORD_USER if user is None else user,
    }


def google_replies(user: dict[str, Any] | None = None) -> dict[tuple[str, str], Any]:
    return {
        ("POST", GOOGLE_TOKEN_URL): {
            "access_token": "gg-token",
            "token_type": "Bearer",
        },
        ("GET", GOOGLE_USERINFO_URL): GOOGLE_USER if user is None else user,
    }


STEAM_ID = "76561197960435530"
STEAM_SUMMARIES_URL = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/"


def steam_params(sent_return_to: str, /, **overrides: str) -> dict[str, str]:
    """What Steam sends back to ``sent_return_to`` (whose query carries
    ``state``) after a good sign-in. Each override replaces one
    ``openid.<key>`` (``claimed_id=...``) and nothing else."""
    query = parse_qs(urlsplit(sent_return_to).query)
    claimed = f"https://steamcommunity.com/openid/id/{STEAM_ID}"
    params = {
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.mode": "id_res",
        "openid.op_endpoint": STEAM_LOGIN_URL,
        "openid.claimed_id": claimed,
        "openid.identity": claimed,
        "openid.return_to": sent_return_to,
        "openid.response_nonce": "2026-12-23T12:00:00ZabcDEF",
        "openid.assoc_handle": "1234567890",
        "openid.signed": (
            "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,"
            "assoc_handle"
        ),
        "openid.sig": "c2lnbmF0dXJl",
    }
    for key, value in overrides.items():
        params[f"openid.{key}"] = value
    return {**{key: values[0] for key, values in query.items()}, **params}


def steam_replies(
    is_valid: str = "true", summaries: Any = None
) -> dict[tuple[str, str], Any]:
    """``check_authentication``'s key-value reply, already parsed into a dict
    as ``http_json`` does; plus ``GetPlayerSummaries`` when given."""
    replies: dict[tuple[str, str], Any] = {
        ("POST", STEAM_LOGIN_URL): {
            "ns": "http://specs.openid.net/auth/2.0",
            "is_valid": is_valid,
        }
    }
    if summaries is not None:
        replies[("GET", steam_summaries_url())] = summaries
    return replies


def steam_summaries_url(key: str = "test-steam-key") -> str:
    return f"{STEAM_SUMMARIES_URL}?{urlencode({'key': key, 'steamids': STEAM_ID})}"


def persona(name: str) -> dict[str, Any]:
    return {"response": {"players": [{"steamid": STEAM_ID, "personaname": name}]}}


def install(
    monkeypatch: pytest.MonkeyPatch, replies: dict[tuple[str, str], Any] | None = None
) -> FakeNetwork:
    fake = FakeNetwork(replies)
    monkeypatch.setattr(network, "http_json", fake)
    return fake
