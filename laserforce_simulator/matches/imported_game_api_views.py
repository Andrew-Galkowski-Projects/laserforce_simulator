"""IMPORT-07: ``GET /api/imported-games/``, the Account's Imported games (spec #641 D4).

One item per ``ActualGameLog.game_key``, newest first, paged by game. Ownership is
the Rounds' own (``owned_game_round_q``): an Imported game has no row of its own.
The logic is in ``imported_game_services``.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.db.models import QuerySet
from django.utils.decorators import method_decorator
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from accounts.permissions import owned_game_round_q
from laserforce_simulator.api.viewsets import ListOnlyFilterMixin
from matches.imported_game_services import (
    GAME_KEY_LOOKUP,
    imported_game_keys,
    imported_games,
)
from matches.models import GameRound
from matches.serializers import ImportedGameSerializer


# Exempt from `LoginRequiredMiddleware` like every API view: the settings-level
# `IsAuthenticated` gives an anonymous request DRF's 401 JSON.
@method_decorator(login_not_required, name="dispatch")
class ImportedGameViewSet(ListOnlyFilterMixin, GenericViewSet):
    # Class-level queryset for the DRF router's basename introspection only.
    queryset = GameRound.objects.none()
    # No filters or ``?ordering=`` (spec #641 D4): the games' order is fixed.
    filter_backends: list = []

    def get_queryset(self) -> QuerySet[GameRound]:
        return GameRound.objects.filter(
            owned_game_round_q(self.request.user), actual_game_log__isnull=False
        )

    def list(self, request: Request) -> Response:
        rounds = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(imported_game_keys(rounds))  # type: ignore[arg-type]
        keys = [row[GAME_KEY_LOOKUP] for row in page or []]
        games = imported_games(rounds, keys)
        return self.get_paginated_response(
            ImportedGameSerializer(games, many=True).data
        )
