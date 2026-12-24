"""UX-03 - Google (OAuth2 / OpenID Connect, scope ``openid email profile``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import DISPLAY_NAME_MAX, ProviderIdentity
from .oauth2 import OAuth2Provider, required_str


def _identity(user: Mapping[str, Any]) -> ProviderIdentity:
    """``name``, else the email; the email only when ``email_verified``."""
    raw_email = user.get("email") or ""
    name = user.get("name") or raw_email
    email = raw_email if user.get("email_verified") is True else None
    return ProviderIdentity(
        provider="google",
        uid=required_str(user, "sub"),
        display_name=str(name)[:DISPLAY_NAME_MAX],
        email=email or None,
    )


PROVIDER = OAuth2Provider(
    id="google",
    name="Google",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
    scope="openid email profile",
    settings_prefix="GOOGLE",
    to_identity=_identity,
)
