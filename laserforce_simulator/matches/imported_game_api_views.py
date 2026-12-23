"""IMPORT-07: ``GET /api/imported-games/``, the Account's Imported games (spec #641 D4).

One item per ``ActualGameLog.game_key``, newest first, paged by game. Ownership is
the Rounds' own (``owned_game_round_q``): an Imported game has no row of its own.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.decorators import login_not_required
from django.db.models import Min, QuerySet
from django.utils.decorators import method_decorator
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from accounts.permissions import owned_game_round_q
from matches.models import ActualGameLog, GameRound
from matches.serializers import GameRoundListSerializer

_KEY = "actual_game_log__game_key"


def _round_order(game_round: GameRound) -> tuple:
    number = game_round.actual_game_log.round_in_game
    return (number is None, number or 0, game_round.date_played, game_round.pk)


def imported_game_items(rounds: QuerySet[GameRound], keys: list[str]) -> list[dict]:
    """The games ``keys`` names, in that order, each with its rounds."""
    by_key: dict[str, list[GameRound]] = {key: [] for key in keys}
    page_rounds = (
        rounds.filter(**{f"{_KEY}__in": keys})
        .select_related("actual_game_log", "team_red", "team_blue", "winner")
        .defer("actual_game_log__content", "actual_game_log__entity_players")
    )
    for game_round in page_rounds:
        by_key[game_round.actual_game_log.game_key].append(game_round)
    when = serializers.DateTimeField()
    items = []
    for key, game_rounds in by_key.items():
        game_rounds.sort(key=_round_order)
        items.append(
            {
                "key": key,
                "map_name": game_rounds[0].actual_game_log.map_name,
                "started_at": when.to_representation(
                    min(r.date_played for r in game_rounds)
                ),
                "rounds": [
                    {
                        **GameRoundListSerializer(r).data,
                        "round_in_game": r.actual_game_log.round_in_game,
                    }
                    for r in game_rounds
                ],
            }
        )
    return items


# Exempt from `LoginRequiredMiddleware` like every API view: the settings-level
# `IsAuthenticated` gives an anonymous request DRF's 401 JSON.
@method_decorator(login_not_required, name="dispatch")
class ImportedGameViewSet(GenericViewSet):
    # Class-level queryset for the DRF router's basename introspection only.
    queryset = ActualGameLog.objects.none()

    def list(self, request: Request) -> Response:
        rounds = GameRound.objects.filter(
            owned_game_round_q(request.user), actual_game_log__isnull=False
        )
        games: Any = (
            rounds.values(_KEY)
            .annotate(started_at=Min("date_played"))
            .order_by("-started_at", f"-{_KEY}")
        )
        page = self.paginate_queryset(games)
        keys = [row[_KEY] for row in page or []]
        return self.get_paginated_response(imported_game_items(rounds, keys))
