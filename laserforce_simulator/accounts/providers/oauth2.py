"""UX-03 (ADR-0052) - the OAuth2 authorization code flow Discord and Google share.

Each provider module builds one ``OAuth2Provider`` with its URLs, scope,
settings prefix and a function that turns its user reply into a
``ProviderIdentity``. No provider token is kept after the user reply is read.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from django.conf import settings

from . import network
from .base import CANCELLED, PROVIDER_FAILED, ProviderError, ProviderIdentity


def required_str(body: Mapping[str, Any], key: str) -> str:
    """``body[key]`` as a non-empty string (a number id is accepted), else
    ``ProviderError("provider")``."""
    value = body.get(key)
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
        raise ProviderError(PROVIDER_FAILED)
    return str(value)


@dataclass(frozen=True)
class OAuth2Provider:
    id: str
    name: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    scope: str
    # ``<PREFIX>_CLIENT_ID`` / ``<PREFIX>_CLIENT_SECRET`` in settings.
    settings_prefix: str
    to_identity: Callable[[Mapping[str, Any]], ProviderIdentity]

    def _client_id(self) -> str:
        return getattr(settings, f"{self.settings_prefix}_CLIENT_ID", "")

    def _client_secret(self) -> str:
        return getattr(settings, f"{self.settings_prefix}_CLIENT_SECRET", "")

    def is_configured(self) -> bool:
        return bool(self._client_id() and self._client_secret())

    def authorization_url(self, state: str, redirect_uri: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id(),
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": self.scope,
                "state": state,
            }
        )
        return f"{self.authorize_url}?{query}"

    def fetch_identity(
        self, params: Mapping[str, str], redirect_uri: str
    ) -> ProviderIdentity:
        """Trade the callback's ``code`` for a token, then read the user."""
        error = params.get("error")
        if error:
            raise ProviderError(
                CANCELLED if error == "access_denied" else PROVIDER_FAILED
            )
        code = params.get("code")
        if not code:
            raise ProviderError(PROVIDER_FAILED)
        try:
            token = network.http_json(
                "POST",
                self.token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self._client_id(),
                    "client_secret": self._client_secret(),
                },
                headers={"Accept": "application/json"},
            )
            access = required_str(token, "access_token")
            user = network.http_json(
                "GET",
                self.userinfo_url,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {access}",
                },
            )
        except (OSError, ValueError) as failure:
            raise ProviderError(PROVIDER_FAILED) from failure
        return self.to_identity(user)
