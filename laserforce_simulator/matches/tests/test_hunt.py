"""CAL-10: the Hunt for an enemy team's last players (``sim_helpers.hunt``).

Grid from ``test_downed_option``: a cell sees every floor cell in its row and column.
"""

from __future__ import annotations

import random

import pytest

from matches.sim_helpers import hunt
from matches.sim_helpers.hunt import hunt_goal, hunting, newest_sighting
from matches.sim_helpers.pathfinding import choose_goal_cell
from matches.sim_helpers.player_state import PlayerState
from matches.tests.test_downed_option import OPEN, _ps, _remember

NOW = 1000
LAST = (12, 25)


def _scene(
    role: str = "scout", enemies: int = 1
) -> tuple[PlayerState, PlayerState, PlayerState, list[PlayerState]]:
    """``(hunter, mate, last, everyone)``: nobody of red sees the last blue player."""
    hunter = _ps("red_scout_1", "red", (7, 3), role)
    mate = _ps("red_scout_2", "red", (2, 4))
    last = _ps("blue_commander_1", "blue", LAST, "commander")
    rest = [_ps(f"blue_scout_{i}", "blue", (14, 29)) for i in range(1, enemies)]
    return hunter, mate, last, [hunter, mate, last, *rest]


# --- who hunts, and when --------------------------------------------------------


@pytest.mark.parametrize(
    "enemies, on", [(1, True), (hunt.HUNT_LEFT, True), (hunt.HUNT_LEFT + 1, False)]
)
def test_it_is_on_only_against_the_last_few(enemies: int, on: bool) -> None:
    hunter, _, _, everyone = _scene(enemies=enemies)
    assert hunting(hunter, everyone) is on


def test_an_eliminated_enemy_does_not_count() -> None:
    hunter, _, _, everyone = _scene(enemies=hunt.HUNT_LEFT + 1)
    everyone[-1].final_lives = 0
    assert hunting(hunter, everyone)


@pytest.mark.parametrize(
    "role, on",
    [
        ("commander", True),
        ("heavy", True),
        ("scout", True),
        ("medic", False),
        ("ammo", False),
    ],
)
def test_supports_stay_back(role: str, on: bool) -> None:
    hunter, _, _, everyone = _scene(role)
    assert hunting(hunter, everyone) is on


def test_no_hunt_without_shots_enemies_or_the_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hunter, _, last, everyone = _scene()
    last.final_lives = 0
    assert not hunting(hunter, everyone)
    last.final_lives = 5
    hunter.final_shots = 0
    assert not hunting(hunter, everyone)
    hunter.final_shots = 5
    monkeypatch.setattr(hunt, "HUNT_LEFT", 0)
    state = random.getstate()
    assert hunt_goal(hunter, everyone, OPEN, NOW) is None
    assert random.getstate() == state


# --- shared sightings -----------------------------------------------------------


def test_a_hunter_goes_where_a_teammate_saw_the_enemy() -> None:
    hunter, mate, last, everyone = _scene()
    _remember(mate, last, NOW - 20)
    assert hunt_goal(hunter, everyone, OPEN, NOW) == LAST


def test_the_newest_sighting_wins() -> None:
    hunter, mate, last, everyone = _scene()
    _remember(hunter, last, NOW - 30)
    last.cell_row, last.cell_col = 11, 20
    _remember(mate, last, NOW - 5)
    assert newest_sighting(hunter, everyone, NOW) == (last.tag_id, (11, 20), NOW - 5)


@pytest.mark.parametrize("why", ["too old", "teammate out", "enemy out"])
def test_a_sighting_that_does_not_count(why: str) -> None:
    hunter, mate, last, everyone = _scene()
    late = why == "too old"
    _remember(mate, last, NOW - hunt.HUNT_SIGHTING_TICKS - 1 if late else NOW - 1)
    if why == "teammate out":
        mate.final_lives = 0
    elif why == "enemy out":
        last.final_lives = 0
    assert newest_sighting(hunter, everyone, NOW) is None


# --- the sweep ------------------------------------------------------------------


def test_an_empty_cell_in_sight_is_swept_around() -> None:
    hunter, mate, last, everyone = _scene()
    _remember(mate, last, NOW - 5)
    hunter.cell_row, hunter.cell_col = 12, 3  # sees LAST's row
    last.cell_row, last.cell_col = 2, 20  # ... which the enemy has left
    goal = hunt_goal(hunter, everyone, OPEN, NOW)
    assert goal is not None
    assert abs(goal[0] - LAST[0]) + abs(goal[1] - LAST[1]) <= OPEN.squares(
        hunt.HUNT_SWEEP_FEET
    )
    assert hunt_goal(hunter, everyone, OPEN, NOW + 1) == goal  # until it gets there
    _remember(mate, last, NOW + 2)
    assert hunt_goal(hunter, everyone, OPEN, NOW + 3) == (2, 20)


def test_with_no_sighting_it_sweeps_the_floor_a_cell_at_a_time() -> None:
    hunter, _, _, everyone = _scene()
    first = hunt_goal(hunter, everyone, OPEN, NOW)
    assert first is not None and first != LAST
    assert hunt_goal(hunter, everyone, OPEN, NOW + 1) == first
    hunter.cell_row, hunter.cell_col = first
    goals = set()
    for tick in range(20):
        goal = hunt_goal(hunter, everyone, OPEN, NOW + tick)
        assert goal is not None
        goals.add(goal)
        hunter.cell_row, hunter.cell_col = goal
    assert len(goals) > 10


# --- the goal pass --------------------------------------------------------------


def test_it_drives_the_goal_until_the_hunt_is_off() -> None:
    hunter, mate, last, everyone = _scene()
    hunter._committed_goal = ((1, 1), False, 10**6)
    _remember(mate, last, NOW - 5)

    def goal() -> tuple[int, int] | None:
        return choose_goal_cell(hunter, everyone, {}, OPEN, "", NOW, "ticks")

    assert goal() == LAST
    assert hunter._committed_goal is None
    last.final_lives = 0
    hunter._committed_goal = ((1, 1), False, 10**6)
    assert goal() == (1, 1)
