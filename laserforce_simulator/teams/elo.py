"""STAT-03 -- Elo ratings from Round results (pure Python).

Every Player starts at ``ELO_START``. A Round is one game between two Sides: a
Side's strength is the mean Elo of its Players, and each of its Players gains or
loses the same amount, by the usual Elo formula. No Django, no RNG, no I/O.
"""

from collections.abc import Iterable
from typing import NamedTuple

ELO_START = 1500
# The most one Round can move a rating; an even Round moves it by half of this.
ELO_K = 24
# A Side this far ahead is expected to win 10 times for every loss.
_ELO_SCALE = 400


class EloRound(NamedTuple):
    """One finished Round: the Player ids of each Side and its points."""

    round_id: int
    red: tuple[int, ...]
    blue: tuple[int, ...]
    red_points: int
    blue_points: int


def elo_history(rounds: Iterable[EloRound], player_id: int) -> dict[int, float]:
    """``{round_id: Elo after that Round}`` for the Rounds ``player_id`` played.

    ``rounds`` is every Round that counts, oldest first: the Rounds of others
    decide how strong this Player's opponents are. A Round with nobody on one
    Side changes no rating.
    """
    ratings: dict[int, float] = {}
    history: dict[int, float] = {}
    for r in rounds:
        if r.red and r.blue:
            red_mean = sum(ratings.get(p, ELO_START) for p in r.red) / len(r.red)
            blue_mean = sum(ratings.get(p, ELO_START) for p in r.blue) / len(r.blue)
            expected = 1 / (1 + 10 ** ((blue_mean - red_mean) / _ELO_SCALE))
            if r.red_points == r.blue_points:
                actual = 0.5
            else:
                actual = 1.0 if r.red_points > r.blue_points else 0.0
            change = ELO_K * (actual - expected)
            for p in r.red:
                ratings[p] = ratings.get(p, ELO_START) + change
            for p in r.blue:
                ratings[p] = ratings.get(p, ELO_START) - change
        if player_id in r.red or player_id in r.blue:
            history[r.round_id] = float(ratings.get(player_id, ELO_START))
    return history
