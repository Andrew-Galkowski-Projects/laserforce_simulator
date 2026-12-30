"""STAT-03 -- the Rounds behind the career page's Elo line.

Reads every finished Round the Account may see (its own plus Unmanaged, ADR-0038)
and hands them to the pure ``teams.elo``. Nothing is stored or cached: a rating is
always the replay of the Rounds that exist now, so a deleted or late-imported Round
never leaves a wrong number behind.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from accounts.permissions import owned_game_round_q
from matches.models import GameRound, PlayerRoundState

from .elo import EloRound, elo_history

if TYPE_CHECKING:
    from django.contrib.auth.base_user import AbstractBaseUser


def player_elo_by_round(
    player_id: int, *, user: "AbstractBaseUser | None"
) -> dict[int, float]:
    """``{game_round_id: Elo after it}``, oldest first, for one Player."""
    visible = GameRound.objects.filter(owned_game_round_q(user), is_completed=True)
    sides: dict[tuple[int, str], list[int]] = defaultdict(list)
    states = PlayerRoundState.objects.filter(game_round__in=visible).values_list(
        "game_round_id", "team_color", "player_id"
    )
    for round_id, color, pid in states.iterator():
        sides[round_id, color].append(pid)
    rounds = visible.order_by("date_played", "pk").values_list(
        "pk", "red_points", "blue_points"
    )
    return elo_history(
        (
            EloRound(
                pk,
                tuple(sides.get((pk, "red"), ())),
                tuple(sides.get((pk, "blue"), ())),
                red_points,
                blue_points,
            )
            for pk, red_points, blue_points in rounds
        ),
        player_id,
    )
