"""UX-03 (ADR-0052) - the provider layer: Discord and Google (OAuth2),
Steam (OpenID 2.0).

The public seam is ``ProviderIdentity``, ``ProviderError``,
``configured_providers``, ``provider_name``, ``authorization_url`` and
``fetch_identity``. Every network call goes through
``accounts.providers.network.http_json``, the one function tests replace.

Adding a provider: write its module (a ``PROVIDER`` object with the
``base.Provider`` shape) and add it to ``_REGISTERED`` below. The tuple's order
is the order every list of providers comes in.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.conf import settings

from . import discord, google, network, steam
from .base import Provider, ProviderError, ProviderIdentity

_REGISTERED: tuple[Provider, ...] = (
    discord.PROVIDER,
    google.PROVIDER,
    steam.PROVIDER,
)
_PROVIDERS: dict[str, Provider] = {provider.id: provider for provider in _REGISTERED}

__all__ = [
    "ProviderError",
    "ProviderIdentity",
    "authorization_url",
    "configured_providers",
    "fetch_identity",
    "network",
    "provider_name",
]


def configured_providers() -> list[str]:
    """The providers with complete settings, in registration order.

    Always ``[]`` in the Desktop App (decision 8).
    """
    if settings.DESKTOP_APP:
        return []
    return [provider.id for provider in _REGISTERED if provider.is_configured()]


def provider_name(provider: str) -> str:
    """``"Discord"`` for ``"discord"``; raises ``KeyError`` for an unknown id."""
    return _PROVIDERS[provider].name


def authorization_url(provider: str, state: str, redirect_uri: str) -> str:
    """Where to send the browser to sign in at ``provider``."""
    return _PROVIDERS[provider].authorization_url(state, redirect_uri)


def fetch_identity(
    provider: str, params: Mapping[str, str], redirect_uri: str
) -> ProviderIdentity:
    """The identity behind the callback's ``params``; raises ``ProviderError``."""
    return _PROVIDERS[provider].fetch_identity(params, redirect_uri)
