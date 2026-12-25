"""UX-03 - Discord (OAuth2, scope ``identify email``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import DISPLAY_NAME_MAX, ProviderIdentity
from .oauth2 import OAuth2Provider, required_str


def _identity(user: Mapping[str, Any]) -> ProviderIdentity:
    """``global_name``, else ``username``; the email only when ``verified``."""
    name = user.get("global_name") or user.get("username") or ""
    email = user.get("email") if user.get("verified") is True else None
    return ProviderIdentity(
        provider="discord",
        uid=required_str(user, "id"),
        display_name=str(name)[:DISPLAY_NAME_MAX],
        email=email or None,
    )


PROVIDER = OAuth2Provider(
    id="discord",
    name="Discord",
    authorize_url="https://discord.com/oauth2/authorize",
    token_url="https://discord.com/api/oauth2/token",
    userinfo_url="https://discord.com/api/users/@me",
    scope="identify email",
    settings_prefix="DISCORD",
    to_identity=_identity,
)
