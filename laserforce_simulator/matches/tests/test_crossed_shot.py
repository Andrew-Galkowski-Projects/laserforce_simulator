"""CAL-11: the Crossed shot (``shot.CROSSED_SHOT_CHANCE``): a player Downed by an enemy
it was facing may have fired in the same instant, and both Shots count.

``OPEN`` is ``test_downed_option``'s floor: both players stand in row 7, in sight.
"""

from __future__ import annotations

from typing import Any

import pytest

from matches.sim_helpers import shot
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.shot import SHOT_KIND_INITIAL, resolve_shot
from matches.tests.test_downed_option import OPEN, _ctx, _ps

TICK = 100


@pytest.fixture(autouse=True)
def _every_shot_lands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shot, "CROSSED_SHOT_CHANCE", 1.0)
    monkeypatch.setattr(shot.random, "randint", lambda low, high: low)


def _duel() -> tuple[PlayerState, PlayerState]:
    """Two Scouts face to face."""
    one, two = _ps("red_scout_1", "red", (7, 3)), _ps("blue_scout_1", "blue", (7, 9))
    one.heading, two.heading = 0, 180
    return one, two


def _shoot(one: PlayerState, two: PlayerState, movement_ctx: Any = OPEN) -> Any:
    ctx = _ctx(movement_ctx, [one, two])
    return resolve_shot(one, two, TICK, kind=SHOT_KIND_INITIAL, ctx=ctx)


def test_both_go_down_in_the_same_instant() -> None:
    one, two = _duel()
    assert _shoot(one, two).downed
    assert (one.final_lives, two.final_lives) == (9, 9)
    assert (one.last_downed_time, two.last_downed_time) == (TICK, TICK)
    # one Shot each: a Crossed shot is not itself crossed
    assert (one.final_shots, two.final_shots) == (19, 19)
    assert (one.counters.points_scored, two.counters.points_scored) == (80, 80)


def test_the_last_life_still_fires() -> None:
    one, two = _duel()
    two.final_lives = 1
    assert _shoot(one, two).eliminated
    assert one.final_lives == 9


@pytest.mark.parametrize(
    "why",
    ["back turned", "gun cooling", "no shots", "already Down", "a person", "luck"],
)
def test_no_crossed_shot(why: str, monkeypatch: pytest.MonkeyPatch) -> None:
    one, two = _duel()
    if why == "back turned":
        two.heading = 0
    if why == "gun cooling":
        two.last_shot_time = TICK
    if why == "no shots":
        two.final_shots = 0
    if why == "already Down":  # in its Reset window
        two.last_downed_time = TICK - 10
    if why == "a person":  # a person's own player fires only when they click
        two.is_live = True
    if why == "luck":
        monkeypatch.setattr(shot, "CROSSED_SHOT_CHANCE", 0.0)
    assert _shoot(one, two).downed
    assert one.final_lives == 10


def test_a_round_without_a_map_has_none() -> None:
    one, two = _duel()
    one.current_zone = two.current_zone = 1
    assert _shoot(one, two, None).downed
    assert one.final_lives == 10


def test_a_hit_that_leaves_shields_up_is_not_crossed() -> None:
    one, two = _duel()
    two.shields = two.max_shields = 3
    assert not _shoot(one, two).downed
    assert one.final_lives == 10
