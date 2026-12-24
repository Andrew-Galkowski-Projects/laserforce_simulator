"""UX-03 test kit: fake provider credentials and a recording ``http_json``.

``FakeNetwork`` replaces ``accounts.providers.network.http_json`` (the only
function that touches the network): it records each call and answers it from
canned replies keyed by ``(method, url)``. A reply that is an exception is
raised instead.
"""

from __future__ import annotations

import urllib.error
from typing import Any

import pytest
from django.test import override_settings

from accounts.providers import network

DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_ME_URL = "https://discord.com/api/users/@me"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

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


def install(
    monkeypatch: pytest.MonkeyPatch, replies: dict[tuple[str, str], Any] | None = None
) -> FakeNetwork:
    fake = FakeNetwork(replies)
    monkeypatch.setattr(network, "http_json", fake)
    return fake
