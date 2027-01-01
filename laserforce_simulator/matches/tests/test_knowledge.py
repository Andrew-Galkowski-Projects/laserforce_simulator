"""MECH-13: a player goes by what it saw and heard of its teammates."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from matches.sim_helpers import goal_scoring, knowledge, resupply_visit, teammates
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.pathfinding import _join_goal, choose_goal_cell
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.support_survival import Callout, Visit, hold_allows
from matches.sim_helpers.teammates import StatusCall
from matches.sim_helpers.time_constants import RESPAWN_TICKS
from matches.sim_helpers.weights import _elsewhere
from matches.tests.test_downed_option import OPEN, _ps

NOW = 100
HERE, THERE = (7, 3), (7, 10)


def remember(player: PlayerState, *others: PlayerState, tick: int = NOW) -> None:
    """*player* saw every one of *others* at *tick*, where they are now."""
    for other in others:
        player.player_memory[other.tag_id_key] = knowledge.sighting(other, tick)


def _apart(**sight: set[str]) -> MapContext:
    """The open map with a wall between everybody, bar the *sight* lines given."""
    return replace(
        OPEN,
        sight_data={"0,0": frozenset()} | {k: frozenset(v) for k, v in sight.items()},
    )


def _pair(role: str = "medic") -> tuple[PlayerState, PlayerState]:
    return _ps("red_scout_1", "red", HERE), _ps(f"red_{role}", "red", THERE, role)


def _said(mate: PlayerState, cell: tuple[int, int], tick: int, down: bool = False):
    return StatusCall(1.0, 1.0, cell, down, tick)


@pytest.fixture
def all_knowing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(knowledge, "KNOWN_ONLY", False)


# --- where a teammate is ------------------------------------------------------


def test_the_newest_of_sight_memory_and_a_call() -> None:
    scout, medic = _pair()
    assert knowledge.mate_cell(scout, medic, _apart()) is None
    remember(scout, medic, tick=NOW - 50)
    medic.cell_row = 2
    assert knowledge.mate_cell(scout, medic, _apart()) == THERE
    scout.status_calls["red_medic"] = _said(medic, (4, 4), NOW - 60)
    assert knowledge.mate_cell(scout, medic, _apart()) == THERE
    scout.status_calls["red_medic"] = _said(medic, (4, 4), NOW - 40)
    assert knowledge.mate_cell(scout, medic, _apart()) == (4, 4)
    seen = _apart(**{"7,3": {"2,10"}})
    assert knowledge.mate_cell(scout, medic, seen) == (2, 10)


def test_without_the_rule_the_true_cell(all_knowing: None) -> None:
    scout, medic = _pair()
    assert knowledge.mate_cell(scout, medic, _apart()) == THERE


def test_a_remembered_down_is_over_after_a_reset() -> None:
    scout, medic = _pair()
    medic.last_downed_time = NOW - 1
    assert knowledge.seems_active(scout, medic, _apart(), NOW)  # nobody said so
    remember(scout, medic)
    medic.last_downed_time = None
    assert not knowledge.seems_active(scout, medic, _apart(), NOW + 1)
    assert knowledge.seems_active(scout, medic, _apart(), NOW + RESPAWN_TICKS)
    scout.status_calls["red_medic"] = _said(medic, THERE, NOW + 2, down=True)
    assert not knowledge.seems_active(scout, medic, _apart(), NOW + RESPAWN_TICKS)


# --- a cell seen empty --------------------------------------------------------


def test_a_teammates_cell_seen_empty_is_forgotten() -> None:
    scout, medic = _pair()
    still, enemy = _ps("red_ammo", "red", (7, 8), "ammo"), _ps(
        "blue_heavy", "blue", (7, 9)
    )
    remember(scout, medic, still, enemy)
    medic.cell_col = enemy.cell_col = 20
    knowledge.forget_empty(scout, [still], {"7,8", "7,9", "7,10"})
    entry = scout.player_memory["red_medic"]
    assert (entry["cell"], entry["timestamp"], entry["role"]) == (None, NOW, "medic")
    assert knowledge.mate_cell(scout, medic, _apart()) is None
    assert scout.player_memory["red_ammo"]["cell"] == (7, 8)
    assert scout.player_memory["blue_heavy"]["cell"] == (7, 9)  # still about


@pytest.mark.parametrize("switch", ["KNOWN_ONLY", "FORGET_EMPTY"])
def test_a_cell_out_of_sight_or_switched_off_is_kept(
    monkeypatch: pytest.MonkeyPatch, switch: str
) -> None:
    scout, medic = _pair()
    remember(scout, medic)
    knowledge.forget_empty(scout, [], {"1,1"})
    assert scout.player_memory["red_medic"]["cell"] == THERE
    monkeypatch.setattr(knowledge, switch, False)
    knowledge.forget_empty(scout, [], {"7,10"})
    assert scout.player_memory["red_medic"]["cell"] == THERE


# --- finding the supports -----------------------------------------------------


def test_a_visitor_with_no_idea_goes_home() -> None:
    scout, medic = _pair()
    ctx = replace(_apart(), spawn_cells={"red": (7, 0)})
    assert resupply_visit.visit_goal(scout, [medic], ctx) == (7, 0)
    remember(scout, medic)
    assert resupply_visit.visit_goal(scout, [medic], ctx) == THERE


@pytest.mark.parametrize("sight, asks", [({}, True), ({"7,3": {"7,10"}}, False)])
def test_a_visitor_asks_where_the_supports_are(
    monkeypatch: pytest.MonkeyPatch, sight: dict, asks: bool
) -> None:
    monkeypatch.setattr("random.random", lambda: 0.0)
    scout, medic = _pair()
    scout.final_lives, scout.final_shots = scout.max_lives, scout.max_shots
    scout.visit = Visit(phase="at", started=NOW - 10, arrived=NOW - 5)
    everyone = [scout, medic]
    assert teammates.call_status(scout, everyone, _apart(**sight), NOW) is asks
    answer = {"red_medic": knowledge.sighting(medic, NOW)} if asks else {}
    assert scout.player_memory == answer


def test_a_medic_goes_on_until_it_sees_the_caller_is_better() -> None:
    scout, medic = _pair()
    medic.support_callouts = [Callout("red_scout_1", HERE, NOW)]
    everyone = [scout, medic]
    assert scout.final_lives > 3
    find = resupply_visit.freshest_callout
    assert find(medic, everyone, NOW, _apart()) == HERE
    assert find(medic, everyone, NOW, _apart(**{"7,10": {"7,3"}})) is None


@pytest.mark.parametrize("known", [False, True])
def test_a_low_ammo_walks_to_where_it_last_saw_its_medic(known: bool) -> None:
    ammo = _ps("red_ammo", "red", HERE, "ammo")
    medic = _ps("red_medic", "red", THERE, "medic")
    ammo.final_lives = 3
    if known:
        remember(ammo, medic)
        medic.cell_row = 1
    goal = choose_goal_cell(
        ammo, [ammo, medic], OPEN.spawn_cells, _apart(), "hide", NOW, "ticks"
    )
    assert (goal == THERE) is known


# --- teammates out of touch ---------------------------------------------------


def _far(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(knowledge, "comms_reach", lambda zone: 2.0)


def test_supports_out_of_touch_do_not_share_a_visitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ammo = _ps("red_ammo", "red", HERE, "ammo")
    medic = _ps("red_medic", "red", THERE, "medic")
    scout = _ps("red_scout_1", "red", (2, 10))
    everyone, ctx = [ammo, medic, scout], _apart(**{"2,10": {"7,10"}, "7,10": {"2,10"}})
    assert hold_allows(ammo, scout, everyone, NOW, ctx)
    scout.visit = Visit(phase="go", started=NOW)
    assert _join_goal(ammo, everyone, ctx, NOW) is not None
    _far(monkeypatch)
    assert _join_goal(ammo, everyone, ctx, NOW) is None
    scout.visit = None
    remember(ammo, medic)  # the Medic is about: no singles case
    assert not hold_allows(ammo, scout, everyone, NOW, ctx)


def test_only_known_teammates_crowd(monkeypatch: pytest.MonkeyPatch) -> None:
    scout, medic = _pair()
    medic._committed_goal = ((1, 1), False, 9999)

    def marks() -> list:
        return goal_scoring._teammate_marks(scout, [scout, medic], NOW, _apart())

    assert marks() == [[(1, 1)]]  # it says where it goes, not where it is
    _far(monkeypatch)
    assert marks() == []
    remember(scout, medic)
    assert marks() == [[THERE]]


@pytest.mark.parametrize("on_a_map", [True, False])
def test_the_weights_read_the_remembered_zone(on_a_map: bool) -> None:
    scout, medic = _pair()
    scout.known_threats = 0 if on_a_map else None
    scout.current_zone = medic.current_zone = 1
    assert _elsewhere(scout, medic) is on_a_map
    remember(scout, medic)
    assert not _elsewhere(scout, medic)


def test_reading_draws_nothing() -> None:
    scout, medic = _pair()
    remember(scout, medic)
    state = random.getstate()
    knowledge.mate_cell(scout, medic, _apart())
    knowledge.seems_active(scout, medic, _apart(), NOW)
    assert random.getstate() == state
