"""``/api/lobbies/``: games hosted on players' own PCs (``docs/agents/lobbies.md``).

The five calls a game makes answer plain objects, ``{"error": "<key>"}`` for a
refusal, and not the site's envelope: their shape is ``fps_sm5``'s contract. The two
staff calls are the site's own and use the envelope.
"""

from __future__ import annotations

import time
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import views
from rest_framework.exceptions import APIException, NotFound
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response

from .blocks import BlockList
from .board import Board
from .fields import (
    LISTING_FIELDS,
    Endpoint,
    Refused,
    read_body,
    read_key,
    read_lan,
    read_listing,
    read_protocol,
    read_udp,
)
from .source import Source, source_of

MAX_BODY = 1024
#: How often a host should ask who is coming.
POLL_MS = 2000


# One process holds the lobbies (ADR-0056).
board = Board()
block_list = BlockList()


@method_decorator([login_not_required, never_cache], name="dispatch")
class GameAPIView(views.APIView):
    """A call from the game: no sign-in, no cookie, a small JSON object both ways."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    renderer_classes = [JSONRenderer]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if not settings.LOBBIES_HERE:
            raise Refused("not_here", 404)

    def handle_exception(self, exc: Exception) -> Response:
        if isinstance(exc, Refused):
            return Response({"error": exc.key}, status=exc.status)
        if isinstance(exc, APIException):
            return Response({"error": "not_allowed"}, status=exc.status_code)
        raise exc

    def body(self, request: Request, *allowed: str) -> dict[str, Any]:
        # Another site's page can post a plain form here, but not this type.
        if request.content_type.partition(";")[0].strip() != "application/json":
            raise Refused("not_json")
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY:
            raise Refused("too_large", 413)
        return read_body(request._request.body, allowed)


def _check_address(now: float, source: Source, udp: Endpoint) -> None:
    """Refuse a game that names an address not its own, or one that is blocked."""
    if source.public and source.address != udp.address:
        board.mismatch()
        raise Refused("address_mismatch", 403)
    if block_list.holds(now, udp.address):
        raise Refused("blocked", 403)


class LobbiesAPIView(GameAPIView):
    """GET -> the list. POST -> a host reports its lobby."""

    def get(self, request: Request) -> Response:
        source = source_of(request._request)
        return Response({"lobbies": board.read(time.monotonic(), source.address)})

    def post(self, request: Request) -> Response:
        source = source_of(request._request)
        fields = self.body(request, *LISTING_FIELDS, "key", "udp", "lan")
        listing, key = read_listing(fields), read_key(fields)
        udp, lan = read_udp(fields), read_lan(fields)
        now = time.monotonic()
        _check_address(now, source, udp)
        lobby_id = board.report(now, source.address, key, listing, udp, lan)
        return Response({"ok": True, "id": lobby_id, "poll_ms": POLL_MS})


class JoinAPIView(GameAPIView):
    """POST -> a joiner asks for a lobby, and is told where to send."""

    def post(self, request: Request, lobby_id: str) -> Response:
        source = source_of(request._request)
        fields = self.body(request, "protocol", "udp")
        protocol, udp = read_protocol(fields), read_udp(fields)
        now = time.monotonic()
        _check_address(now, source, udp)
        return Response(board.join(now, source.address, lobby_id, protocol, udp))


class JoinsAPIView(GameAPIView):
    """POST -> a host asks who is coming."""

    def post(self, request: Request) -> Response:
        key = read_key(self.body(request, "key"))
        joins = board.joins(time.monotonic(), key)
        return Response({"joins": joins, "poll_ms": POLL_MS})


class RemoveAPIView(GameAPIView):
    """POST -> a host stops."""

    def post(self, request: Request) -> Response:
        board.remove(time.monotonic(), read_key(self.body(request, "key")))
        return Response({"ok": True})


class ManageAPIView(views.APIView):
    """GET -> the lobbies for staff, and how many requests named another address."""

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request: Request) -> Response:
        _require_lobbies_here()
        return Response(
            {
                "lobbies": board.listed(time.monotonic()),
                "address_mismatches": board.mismatches,
            }
        )


class TakeDownAPIView(views.APIView):
    """POST ``{"block"}`` -> staff remove a lobby, and may keep its address out."""

    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request: Request, lobby_id: str) -> Response:
        _require_lobbies_here()
        try:
            lobby = board.take_down(time.monotonic(), lobby_id)
        except Refused:
            raise NotFound("That lobby is gone.") from None
        if request.data.get("block") is True:
            address = lobby.udp.address
            block_list.add(address, lobby.listing["name"], lobby.listing["hosted_by"])
            board.clear_address(address)
        return Response({"id": lobby_id})


def _require_lobbies_here() -> None:
    if not settings.LOBBIES_HERE:
        raise NotFound("This address does not hold the lobby list.")
