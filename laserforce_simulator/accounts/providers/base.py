"""UX-03 (ADR-0052) - what every provider module shares.

``ProviderIdentity`` is what a provider says about the person who came back
from it; ``ProviderError`` is every way that can fail; ``Provider`` is the
shape each provider module's ``PROVIDER`` object has.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

# ProviderError codes; the callback puts them in the SPA's ``?error=``.
CANCELLED = "cancelled"
PROVIDER_FAILED = "provider"

# LinkedIdentity.display_name's max_length.
DISPLAY_NAME_MAX = 255


@dataclass(frozen=True)
class ProviderIdentity:
    """The person a provider vouched for.

    ``email`` is set only for an address the provider says is verified
    (Google ``email_verified``, Discord ``verified``); Steam never sets it.
    """

    provider: str
    uid: str
    display_name: str
    email: str | None


class ProviderError(Exception):
    """A failed provider round trip. ``code`` is ``cancelled`` (the person said
    no at the provider) or ``provider`` (anything else)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Provider(Protocol):
    """One provider module's ``PROVIDER``."""

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    def is_configured(self) -> bool: ...

    def authorization_url(self, state: str, redirect_uri: str) -> str: ...

    def fetch_identity(
        self, params: Mapping[str, str], redirect_uri: str
    ) -> ProviderIdentity: ...
