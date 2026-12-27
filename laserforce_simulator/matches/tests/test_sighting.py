"""MECH-18: the Re-sighting (``sim_helpers.sighting``).

Grids from ``test_downed_option``: a cell sees every floor cell in its row and
column. The red shooter stands on (7, 3); (7, 20) is in its sight, (6, 20) is not.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from matches.sim_helpers import pace, sighting, support_survival
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.sighting import sighting_attempts
from matches.simulation import BatchSimulator, entrypoints
from matches.tests.test_downed_option import OPEN, _ps, _remember

NOW = 100
SEEN = (7, 20)
UNSEEN = (6, 20)


def _pair() -> tuple[PlayerState, PlayerState]:
    """A shooter that remembers one enemy, which has just come into its sight. The
    enemy remembers nobody, so only the shooter can fire."""
    shooter = _ps("red_scout_1", "red", (7, 3))
    enemy = _ps("blue_scout_1", "blue", SEEN)
    shooter.player_awareness = 100
    _remember(shooter, enemy, NOW - 5)
    return shooter, enemy


def _targets(players: list[PlayerState], tick: int = NOW, **kwargs: Any) -> list:
    return [
        (a["attacker"].tag_id, a["defender"].tag_id)
        for a in sighting_attempts(players, tick, OPEN, **kwargs)
    ]


SHOT = [("red_scout_1", "blue_scout_1")]


def test_a_known_enemy_back_in_sight_is_shot_at_on_that_tick() -> None:
    assert _targets(list(_pair())) == SHOT


def test_both_players_of_a_trade_fire() -> None:
    shooter, enemy = _pair()
    enemy.player_awareness = 100
    _remember(enemy, shooter, NOW - 5)
    assert _targets([shooter, enemy]) == [*SHOT, ("blue_scout_1", "red_scout_1")]


def test_an_enemy_still_in_sight_is_no_new_sighting() -> None:
    pair = list(_pair())
    _targets(pair)
    assert _targets(pair, NOW + 1) == []


def test_losing_sight_and_seeing_it_again_is_one() -> None:
    shooter, enemy = _pair()
    _targets([shooter, enemy])
    enemy.cell_row = UNSEEN[0]
    assert _targets([shooter, enemy], NOW + 1) == []
    enemy.cell_row = SEEN[0]
    assert _targets([shooter, enemy], NOW + 2) == SHOT


def test_an_enemy_it_does_not_remember_is_none() -> None:
    shooter, enemy = _pair()
    shooter.player_memory.clear()
    assert _targets([shooter, enemy]) == []


@pytest.mark.parametrize("past_limit, fires", [(0, True), (1, False)])
def test_a_stale_memory_is_none(past_limit: int, fires: bool) -> None:
    shooter, enemy = _pair()
    limit = support_survival.stale_table("ticks")["scout"]
    _remember(shooter, enemy, NOW - limit - past_limit)
    assert bool(_targets([shooter, enemy])) is fires


@pytest.mark.parametrize("awareness, fires", [(41, True), (40, False)])
def test_the_chance_is_player_awareness(
    awareness: int, fires: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    shooter, enemy = _pair()
    shooter.player_awareness = awareness
    monkeypatch.setattr(sighting.random, "random", lambda: 0.40)
    assert bool(_targets([shooter, enemy])) is fires


@pytest.mark.parametrize("blocked", ["holding", "downed", "no shots", "busy"])
def test_a_player_who_cannot_fire_does_not(blocked: str) -> None:
    shooter, enemy = _pair()
    shooter.is_holding = blocked == "holding"  # its Overwatch fires instead
    if blocked == "downed":
        shooter.last_downed_time = NOW - 10
    if blocked == "no shots":
        shooter.final_shots = 0
    busy = {id(shooter)} if blocked == "busy" else set()
    assert _targets([shooter, enemy], busy=busy) == []


def test_an_enemy_that_is_not_taggable_is_no_target() -> None:
    shooter, enemy = _pair()
    enemy.last_downed_time = NOW - 2
    assert _targets([shooter, enemy]) == []


def test_a_cooling_gun_fires_as_soon_as_it_can() -> None:
    shooter, enemy = _pair()
    shooter.last_shot_time = NOW
    assert _targets([shooter, enemy]) == []
    assert _targets([shooter, enemy], NOW + 1) == SHOT


def test_a_sprinter_can_miss_the_sight_and_catch_it_next_tick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shooter, enemy = _pair()
    shooter._sprinted_at = NOW
    monkeypatch.setattr(pace, "SPRINT_BLIND_CHANCE", 1.0)
    assert _targets([shooter, enemy]) == []
    assert _targets([shooter, enemy], NOW + 1) == SHOT


def test_without_a_target_it_draws_no_rng() -> None:
    shooter, enemy = _pair()
    shooter.player_memory.clear()
    random.seed(3)
    before = random.getstate()
    sighting_attempts([shooter, enemy], NOW, OPEN)
    assert random.getstate() == before


def test_no_map_and_switched_off_do_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    pair = list(_pair())
    assert sighting_attempts(pair, NOW, None) == []
    monkeypatch.setattr(sighting, "REENGAGE", False)
    assert sighting_attempts(pair, NOW, OPEN) == []


@pytest.mark.django_db
def test_the_tick_loop_fires_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """A seeded round on a map shoots at a Re-sighting on its tick."""
    from matches.management.commands.lfstats_calibrate import (
        DEFAULT_MAP_FIXTURE,
        _map_context,
    )
    from matches.round_probe import _default_roster

    fired: list[dict] = []
    resolved: list[tuple[int, int]] = []
    real_attempts = entrypoints.sighting_attempts
    real_resolve = entrypoints.resolve_shot

    def spy_attempts(all_alive: list, tick: int, *args: Any) -> list[dict]:
        found = real_attempts(all_alive, tick, *args)
        fired.extend(found)
        return found

    def spy_resolve(attacker: Any, defender: Any, tick: int, **kwargs: Any) -> Any:
        resolved.append((id(attacker), id(defender)))
        return real_resolve(attacker, defender, tick, **kwargs)

    monkeypatch.setattr(entrypoints, "sighting_attempts", spy_attempts)
    monkeypatch.setattr(entrypoints, "resolve_shot", spy_resolve)
    monkeypatch.setattr(BatchSimulator, "ROUND_TICKS", 200)
    random.seed(42)
    BatchSimulator()._simulate_round(
        _default_roster("red"),
        _default_roster("blue"),
        movement_ctx=_map_context(str(DEFAULT_MAP_FIXTURE)),
    )
    assert fired
    pairs = {(id(a["attacker"]), id(a["defender"])) for a in fired}
    assert pairs <= set(resolved)
