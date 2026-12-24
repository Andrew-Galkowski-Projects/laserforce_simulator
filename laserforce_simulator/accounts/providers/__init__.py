"""UX-03 (ADR-0052) - the provider layer: Discord and Google (OAuth2).

The public seam is ``ProviderIdentity``, ``ProviderError``,
``configured_providers``, ``provider_name``, ``authorization_url`` and
``fetch_identity``. Every network call goes through
``accounts.providers.network.http_json``, the one function tests replace.

Adding a provider: write its module (a ``PROVIDER`` object with the
``base.Provider`` shape) and add it to ``_REGISTERED`` below. The tuple's order
is the order every list of providers comes in.
"""

from __future__ import annotations

from .base import ProviderError, ProviderIdentity

__all__ = ["ProviderError", "ProviderIdentity"]
