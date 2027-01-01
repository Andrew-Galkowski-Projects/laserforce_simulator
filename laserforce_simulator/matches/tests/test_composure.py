"""SM5-05: a player who does not adapt shoots and decides worse while its team is
behind."""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from matches.sim_helpers import combat, composure
from matches.sim_helpers.composure import FULL_DEFICIT, HIT_COST, STEADY
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.shot import SHOT_KIND_INITIAL, resolve_shot
from matches.simulation.round_loop import _apply_score_broadcast
from matches.tests.test_downed_option import OPEN, _ps
from matches.tests.test_shot_resolver import _ctx

NOW = 400


def _player(
    adaptability: int = 0, margin: int = FULL_DEFICIT, winning: str = "blue"
) -> PlayerState:
    player = _ps("red_scout", "red", (7, 5))
    player.adaptability = adaptability
    player.score_broadcast_state = {"winning_team": winning, "margin": margin}
    return player


@pytest.mark.parametrize(
    "adaptability, margin, expected",
    [
        (0, FULL_DEFICIT, 1),
        (0, 3 * FULL_DEFICIT, 1),
        (0, FULL_DEFICIT // 2, 0.5),
        (STEADY // 2, FULL_DEFICIT, 0.5),
        (STEADY, FULL_DEFICIT, 0),
        (100, FULL_DEFICIT, 0),
    ],
)
def test_strain_grows_with_the_deficit_and_shrinks_with_adaptability(
    adaptability: int, margin: int, expected: float
) -> None:
    assert composure.strain(_player(adaptability, margin)) == pytest.approx(expected)


@pytest.mark.parametrize("winning", ["red", "tied"])
def test_no_strain_unless_behind(winning: str) -> None:
    assert composure.strain(_player(winning=winning)) == 0


def test_no_strain_before_the_first_score_or_for_a_person_playing() -> None:
    player = _player()
    player.is_live = True
    assert composure.strain(player) == 0
    fresh = _ps("red_scout", "red", (7, 5))
    fresh.adaptability = 0
    assert composure.strain(fresh) == 0


def test_the_broadcast_says_by_how_much() -> None:
    red, blue = _ps("red_scout", "red", (7, 5)), _ps("blue_scout", "blue", (7, 9))
    red.counters.points_scored, blue.counters.points_scored = 300, 1500
    red.score_broadcast_next = blue.score_broadcast_next = NOW
    _apply_score_broadcast([red, blue], NOW)
    assert red.score_broadcast_state["margin"] == 1200


def _best_hit(margin: int, on_a_map: bool) -> int:
    """The highest roll that still hits."""

    def hits(roll: int) -> bool:
        attacker, target = _player(margin=margin), _ps("blue_scout", "blue", (7, 9))
        with patch("matches.sim_helpers.shot.random.randint", return_value=roll):
            ctx = _ctx(all_alive=[attacker, target])
            ctx.movement_ctx = OPEN if on_a_map else None
            return resolve_shot(
                attacker, target, tick=NOW, kind=SHOT_KIND_INITIAL, ctx=ctx
            ).hit

    return max(roll for roll in range(1, 100) if hits(roll))


def test_a_rattled_player_hits_less_on_a_map() -> None:
    assert _best_hit(FULL_DEFICIT, True) == _best_hit(0, True) - HIT_COST
    assert _best_hit(FULL_DEFICIT, False) == _best_hit(0, False)


def test_a_rattled_player_decides_less_sharply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def spread(weights: list, sharpness: int) -> list:
        seen.append(sharpness)
        return weights

    monkeypatch.setattr(combat, "apply_decision_making_spread", spread)
    for player, ctx in ((_player(), OPEN), (_player(STEADY), OPEN), (_player(), None)):
        player.decision_making = 80
        combat.plan_action(player, [player], NOW, ctx, time_domain="ticks")
    assert seen == [40, 80, 80]


def test_nothing_is_drawn() -> None:
    state = random.getstate()
    composure.hit_cost(_player(), SimpleNamespace())
    composure.decision_making(_player(), SimpleNamespace())
    assert random.getstate() == state
