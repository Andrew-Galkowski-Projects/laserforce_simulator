"""Which address a request came from.

Tailscale sets ``X-Forwarded-For`` itself and replaces one the client sent (checked
on 1.104.1, 2027-01-01). It passes ``X-Real-IP`` through, so that is never read.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from django.conf import settings
from django.http import HttpRequest

#: The addresses Tailscale gives the devices of a private network. Players on a phone
#: network can share the first, so it counts only without the Funnel header.
_PRIVATE_NETWORK = [
    ipaddress.ip_network(net) for net in ("100.64.0.0/10", "fd7a:115c:a1e0::/48")
]


@dataclass(frozen=True)
class Source:
    #: The sender's address; for IPv6 its /64, as one home holds all of that.
    address: str
    #: Whether the address is the one the internet sees, so ``udp`` must match it.
    public: bool


def source_of(request: HttpRequest) -> Source:
    remote = str(request.META.get("REMOTE_ADDR", ""))
    if not settings.LOBBIES_BEHIND_TAILSCALE:
        return Source(_sender(remote), public=False)
    forwarded = request.headers.get("X-Forwarded-For", "")
    sender = _sender(forwarded or remote)
    return Source(sender, public=not _on_private_network(request, forwarded))


def _on_private_network(request: HttpRequest, forwarded: str) -> bool:
    if "Tailscale-Funnel-Request" in request.headers:
        return False
    try:
        address = ipaddress.ip_address(forwarded)
    except ValueError:
        return False
    return any(address in net for net in _PRIVATE_NETWORK)


def _sender(text: str) -> str:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return ""
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))
