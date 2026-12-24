"""IMPORT-07: the Account's Imported games, behind ``GET /api/imported-games/`` (spec #641 D4).

An Imported game has no row of its own: it is the Rounds whose Actual game logs share a
``game_key``. ``imported_game_keys`` is the paged list of games, newest first;
``imported_games`` builds one page of them with their Rounds.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db.models import Min, QuerySet

from .models import GameRound

#: The ``GameRound`` lookup of its Imported game's key.
GAME_KEY_LOOKUP = "actual_game_log__game_key"


@dataclass(frozen=True)
class ImportedGame:
    key: str
    map_name: str
    started_at: datetime
    #: By round number, then start. (An unnumbered round is always a game alone.)
    rounds: list[GameRound]


def imported_game_keys(rounds: QuerySet[GameRound]) -> QuerySet:
    """One ``{GAME_KEY_LOOKUP, started_at}`` row per game of ``rounds``.

    Newest first by the game's earliest round start, then key.
    """
    return (
        rounds.values(GAME_KEY_LOOKUP)
        .annotate(started_at=Min("date_played"))
        .order_by("-started_at", GAME_KEY_LOOKUP)
    )


def imported_games(rounds: QuerySet[GameRound], keys: list[str]) -> list[ImportedGame]:
    """The games ``keys`` names, in that order, each with its Rounds of ``rounds``."""
    by_key: dict[str, list[GameRound]] = {key: [] for key in keys}
    page_rounds = (
        rounds.filter(**{f"{GAME_KEY_LOOKUP}__in": keys})
        .select_related("actual_game_log", "team_red", "team_blue", "winner")
        .defer("actual_game_log__content", "actual_game_log__entity_players")
    )
    for game_round in page_rounds:
        by_key[game_round.actual_game_log.game_key].append(game_round)
    games = []
    for key, game_rounds in by_key.items():
        game_rounds.sort(key=_round_order)
        games.append(
            ImportedGame(
                key=key,
                map_name=game_rounds[0].actual_game_log.map_name,
                started_at=min(r.date_played for r in game_rounds),
                rounds=game_rounds,
            )
        )
    return games


def _round_order(game_round: GameRound) -> tuple[int, datetime, int]:
    number = game_round.actual_game_log.round_in_game or 0
    return (number, game_round.date_played, game_round.pk)
