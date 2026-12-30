"""MECH-09: the Same-target rule and the Re-tag (``sim_helpers.retag``).

Grids from ``test_downed_option``: a cell sees every floor cell in its row and
column. The red shooter stands on (7, 3); (7, 20) is in its sight, (6, 20) is not.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from matches.sim_helpers import retag, shot
from matches.sim_helpers.mechanics import choose_tag_target, same_target_barred
from matches.sim_helpers.pathfinding import choose_goal_cell
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.retag import retag_attempts, retag_goal
from matches.sim_helpers.shot import (
    SHOT_KIND_FOLLOW_UP,
    SHOT_KIND_INITIAL,
    SHOT_KIND_OVERWATCH,
    resolve_shot,
)
from matches.simulation import BatchSimulator, entrypoints
from matches.tests.test_downed_option import OPEN, _ctx, _ps, _remember

DOWN = 100
UP = DOWN + 8  # Taggable again: the Reset window opens
SEEN = (7, 20)
UNSEEN = (6, 20)


def _pair(role: str = "scout") -> tuple[PlayerState, PlayerState]:
    """A shooter that watched an enemy go Down at ``DOWN``, tagged by a teammate."""
    shooter = _ps("red_scout_1", "red", (7, 3), role)
    enemy = _ps("blue_scout_1", "blue", SEEN)
    shooter.player_awareness = 100
    enemy.last_downed_time = DOWN
    enemy.last_hit_by = "red_heavy_1"
    _remember(shooter, enemy, DOWN + 2)
    shooter.player_memory[enemy.tag_id]["status"] = "downed"
    return shooter, enemy


def _targets(players: list[PlayerState], tick: int = UP, **kwargs: Any) -> list:
    return [
        (a["attacker"].tag_id, a["defender"].tag_id)
        for a in retag_attempts(players, tick, OPEN, **kwargs)
    ]


def _lock(shooter: PlayerState, enemy: PlayerState) -> None:
    shooter.last_tagged_id = enemy.tag_id
    enemy.last_hit_by = shooter.tag_id


SHOT = [("red_scout_1", "blue_scout_1")]


# --- the Same-target rule -------------------------------------------------------


def test_the_last_tagger_is_locked_out_until_the_enemy_is_active() -> None:
    shooter, enemy = _pair()
    _lock(shooter, enemy)
    assert same_target_barred(shooter, enemy, UP)
    assert not same_target_barred(shooter, enemy, DOWN + 16)


@pytest.mark.parametrize("unlock", ["shooter hit something", "someone hit the enemy"])
def test_either_side_moving_on_opens_the_lock(unlock: str) -> None:
    shooter, enemy = _pair()
    _lock(shooter, enemy)
    if unlock == "shooter hit something":
        shooter.last_tagged_id = "blue_scout_2"
    else:
        enemy.last_hit_by = "red_ammo_1"
    assert not same_target_barred(shooter, enemy, UP)


def test_a_target_pick_follows_the_lock() -> None:
    shooter, enemy = _pair()
    _lock(shooter, enemy)
    see_all = lambda actor, found, ctx: found  # noqa: E731
    assert choose_tag_target(shooter, [enemy], UP, los_filter=see_all) is None
    enemy.last_hit_by = "red_ammo_1"
    assert choose_tag_target(shooter, [enemy], UP, los_filter=see_all) is enemy


def test_a_locked_shot_is_spent_and_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    shooter, enemy = _pair()
    _lock(shooter, enemy)
    monkeypatch.setattr(shot.random, "randint", lambda low, high: low)
    outcome = resolve_shot(
        shooter, enemy, UP, kind=SHOT_KIND_INITIAL, ctx=_ctx(None, [shooter, enemy])
    )
    assert not outcome.hit
    assert (shooter.final_shots, shooter.counters.shots_missed) == (19, 1)
    assert enemy.final_lives == 10


@pytest.mark.parametrize("kind", [SHOT_KIND_FOLLOW_UP, SHOT_KIND_OVERWATCH])
def test_a_locked_follow_up_or_overwatch_is_not_fired(kind: str) -> None:
    shooter, enemy = _pair()
    _lock(shooter, enemy)
    resolve_shot(shooter, enemy, UP, kind=kind, ctx=_ctx(None, [shooter, enemy]))
    assert (shooter.final_shots, shooter.counters.shots_missed) == (20, 0)


def test_a_hit_records_who_landed_it(monkeypatch: pytest.MonkeyPatch) -> None:
    shooter, enemy = _pair()
    monkeypatch.setattr(shot.random, "randint", lambda low, high: low)
    resolve_shot(
        shooter, enemy, UP, kind=SHOT_KIND_INITIAL, ctx=_ctx(None, [shooter, enemy])
    )
    assert enemy.last_hit_by == shooter.tag_id
    assert same_target_barred(shooter, enemy, UP + 8)


def test_a_missile_locks_its_shooter_out(monkeypatch: pytest.MonkeyPatch) -> None:
    shooter, enemy = _pair("heavy")
    enemy.last_downed_time = None
    BatchSimulator()._complete_missile(shooter, enemy, DOWN)
    assert same_target_barred(shooter, enemy, UP)


def test_a_holder_does_not_waste_overwatch_on_a_locked_enemy() -> None:
    shooter, enemy = _pair()
    shooter.is_holding = True
    collect = BatchSimulator()._collect_overwatch_attempts
    assert collect([shooter, enemy], UP, OPEN)
    _lock(shooter, enemy)
    assert not collect([shooter, enemy], UP, OPEN)


# --- the Shot -------------------------------------------------------------


@pytest.mark.parametrize("tick, fires", [(UP - 1, False), (UP, True), (UP + 8, False)])
def test_it_fires_only_in_the_reset_window(tick: int, fires: bool) -> None:
    assert bool(_targets(list(_pair()), tick)) is fires


def test_one_roll_a_down(monkeypatch: pytest.MonkeyPatch) -> None:
    shooter, enemy = _pair()
    shooter.player_awareness = 40
    monkeypatch.setattr(retag.random, "random", lambda: 0.40)
    assert _targets([shooter, enemy]) == []
    shooter.player_awareness = 100
    assert _targets([shooter, enemy], UP + 1) == []
    enemy.last_downed_time = DOWN + 9  # Downed again, and seen to be
    _remember(shooter, enemy, DOWN + 10)
    assert _targets([shooter, enemy], UP + 9) == SHOT


@pytest.mark.parametrize(
    "blocked", ["locked", "chased", "unseen", "downed", "no shots", "busy", "unknown"]
)
def test_a_player_who_cannot_does_not(
    blocked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    shooter, enemy = _pair()
    if blocked == "locked":
        _lock(shooter, enemy)
    if blocked == "chased":
        monkeypatch.setattr(retag, "may_tag", lambda *args: False)
    if blocked == "unseen":
        enemy.cell_row = UNSEEN[0]
    if blocked == "downed":
        shooter.last_downed_time = UP - 1
    if blocked == "no shots":
        shooter.final_shots = 0
    if blocked == "unknown":
        shooter.player_memory.clear()
    busy = {id(shooter)} if blocked == "busy" else set()
    assert _targets([shooter, enemy], busy=busy) == []


def test_a_cooling_gun_waits() -> None:
    shooter, enemy = _pair()
    shooter.last_shot_time = UP
    assert _targets([shooter, enemy]) == []
    assert _targets([shooter, enemy], UP + 1) == SHOT


def test_without_a_target_it_draws_no_rng() -> None:
    shooter, enemy = _pair()
    before = random.getstate()
    retag_attempts([shooter, enemy], UP - 1, OPEN)
    assert random.getstate() == before


def test_no_map_and_switched_off_do_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    pair = list(_pair())
    assert retag_attempts(pair, UP, None) == []
    monkeypatch.setattr(retag, "RETAG", False)
    assert _targets(pair) == []
    assert retag_goal(pair[0], pair, OPEN, DOWN + 2) is None


# --- the goal -------------------------------------------------------------


@pytest.fixture(autouse=True)
def everybody_goes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(retag, "GOAL_CHANCE", 1.0)


def test_a_player_decides_once_a_down_whether_to_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CAL-11: with everybody going, whole teams stood guard over one player."""
    shooter, enemy = _pair()
    monkeypatch.setattr(retag, "GOAL_CHANCE", 0.5)
    draws = iter([0.5, 0.49])
    monkeypatch.setattr(retag.random, "random", lambda: next(draws))
    for tick in (DOWN + 3, DOWN + 4):  # it stays home for the whole Down
        assert retag_goal(shooter, [shooter, enemy], OPEN, tick) is None
    enemy.last_downed_time = DOWN + 20
    _remember(shooter, enemy, DOWN + 21)
    for tick in (DOWN + 22, DOWN + 23):  # the next Down is a new roll
        assert retag_goal(shooter, [shooter, enemy], OPEN, tick) == (7, 3)


def test_a_player_who_sees_the_cell_stays_to_watch_it() -> None:
    shooter, enemy = _pair()
    assert retag_goal(shooter, [shooter, enemy], OPEN, DOWN + 3) == (7, 3)


def test_a_player_who_does_not_see_it_walks_to_a_cell_that_does() -> None:
    shooter, enemy = _pair()
    shooter.cell_row, shooter.cell_col = 6, 18
    goal = retag_goal(shooter, [shooter, enemy], OPEN, DOWN + 3)
    assert goal is not None and OPEN.can_see(goal, SEEN)


def test_it_drives_the_goal_and_drops_the_old_one() -> None:
    shooter, enemy = _pair()
    shooter._committed_goal = ((1, 1), False, 10_000)
    goal = choose_goal_cell(
        shooter, [shooter, enemy], {}, OPEN, "only_move", DOWN + 3, "ticks"
    )
    assert goal == (7, 3)


@pytest.mark.parametrize(
    "why",
    ["locked", "gone", "active again", "too far", "stubborn enough", "support", "last"],
)
def test_no_goal(why: str) -> None:
    shooter, enemy = _pair("medic" if why == "support" else "scout")
    tick = DOWN + 3
    if why == "locked":
        _lock(shooter, enemy)
    if why == "gone":  # it sees the cell, and the enemy has left it
        enemy.cell_row = UNSEEN[0]
    if why == "active again":
        tick = DOWN + 16
    if why == "too far":
        shooter.cell_row, shooter.cell_col, tick = 0, 0, DOWN + 14
    if why == "stubborn enough":
        enemy.down_chain_count = retag.MAX_RESETS + 1
    if why == "last":  # it never learned of the Down
        shooter.player_memory[enemy.tag_id].update(timestamp=DOWN - 4, status="active")
    assert retag_goal(shooter, [shooter, enemy], OPEN, tick) is None


def test_the_tick_loop_fires_them(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = entrypoints.retag_attempts

    def spy(all_alive: list, tick: int, *args: Any) -> list[dict]:
        calls.append(tick)
        return real(all_alive, tick, *args)

    monkeypatch.setattr(entrypoints, "retag_attempts", spy)
    monkeypatch.setattr(BatchSimulator, "ROUND_TICKS", 20)
    from matches.round_probe import _default_roster

    BatchSimulator()._simulate_round(_default_roster("red"), _default_roster("blue"))
    assert len(calls) >= 19
