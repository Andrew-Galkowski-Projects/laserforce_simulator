"""SM5-03: playing to your own lives and shots, and to what you know of the enemy's."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from matches.sim_helpers import boldness, mechanics
from matches.sim_helpers.boldness import CAREFUL_SHARE, NUKE_LIKELY_TICKS
from matches.sim_helpers.knowledge import sighting
from matches.sim_helpers.modes import Mode, mode_goal
from matches.sim_helpers.pathfinding import _goal_from_action
from matches.sim_helpers.pending_events import PendingNuke
from matches.sim_helpers.player_state import PlayerState
from matches.simulation.round_loop import (
    _apply_nuke_reaction_flags,
    _update_player_memory,
)
from matches.tests.test_downed_option import OPEN, _ps

NOW = 100
#: The open 15 x 30 map with a Base at each end.
MAP = replace(OPEN, spawn_cells={"red": (7, 0), "blue": (7, 29)})


def _player(
    lives: float = 1.0, shots: float = 1.0, role: str = "scout", awareness: int = 100
) -> PlayerState:
    """A *role* in the middle, at these shares of its caps."""
    player = _ps(f"red_{role}", "red", (7, 14), role)
    player.max_lives = player.max_shots = 30
    player.final_lives, player.final_shots = round(30 * lives), round(30 * shots)
    player.resource_awareness = awareness
    return player


def _enemy(role: str = "commander", lives: int = 15) -> PlayerState:
    enemy = _ps(f"blue_{role}", "blue", (7, 20), role)
    enemy.final_lives = lives
    return enemy


# --- how bold -----------------------------------------------------------------


@pytest.mark.parametrize(
    "lives, shots, bold",
    [(1, 1, 1), (2 / 3, 1, 1), (0.5, 1, 0), (1 / 3, 1, -1), (1, 0.1, -1), (0.1, 1, -1)],
)
def test_the_shorter_of_lives_and_shots_counts(
    lives: float, shots: float, bold: float
) -> None:
    assert boldness.boldness(_player(lives, shots), [], NOW) == pytest.approx(bold)


def test_awareness_sets_how_strongly() -> None:
    assert boldness.boldness(_player(awareness=50), [], NOW) == pytest.approx(0.5)
    assert boldness.boldness(_player(awareness=0), [], NOW) == 0


@pytest.mark.parametrize("role", ["medic", "ammo"])
def test_the_supports_keep_their_places(role: str) -> None:
    assert boldness.boldness(_player(0.1, role=role), [], NOW) == 0


def test_a_likely_nuke_makes_a_player_careful() -> None:
    player, commander = _player(0.5), _enemy()
    assert not boldness.nuke_is_likely(player, [commander], NUKE_LIKELY_TICKS - 1)
    assert boldness.boldness(player, [commander], NUKE_LIKELY_TICKS) == pytest.approx(
        -0.6
    )
    player.last_enemy_nuke = 300
    assert not boldness.nuke_is_likely(player, [commander], NUKE_LIKELY_TICKS)
    commander.final_lives = 0
    assert not boldness.nuke_is_likely(player, [commander], 1700)


def test_the_team_under_a_nuke_remembers_it() -> None:
    player, commander = _player(), _enemy()
    pending = PendingNuke(player=commander, complete_time=NOW + 10)
    _apply_nuke_reaction_flags([player, commander], [pending])
    _apply_nuke_reaction_flags([player, commander], [])
    assert (player.last_enemy_nuke, commander.last_enemy_nuke) == (NOW + 10, None)


# --- how far forward ----------------------------------------------------------


def test_depth_goes_from_the_own_base_to_the_enemys() -> None:
    depth = boldness.depth_of(_player(), MAP)
    assert (depth((7, 0)), depth((7, 29))) == (0, 1)
    assert depth((7, 14)) < 0.5 < depth((7, 15))
    assert boldness.depth_of(_player(), OPEN)((7, 14)) == 0.5  # no Bases to tell by


def test_a_bold_player_values_forward_cells_and_a_careful_one_its_own_side() -> None:
    def pull(player: PlayerState) -> float:
        value = boldness.with_depth(player, lambda cell: 0.5, [], MAP, NOW)
        return value((7, 25)) - value((7, 4))

    assert pull(_player()) > 0 > pull(_player(CAREFUL_SHARE))
    assert pull(_player(0.5)) == 0


@pytest.mark.parametrize("mode", [Mode.ATTACK, Mode.CONTROL])
def test_the_goal_follows(monkeypatch: pytest.MonkeyPatch, mode: Mode) -> None:
    monkeypatch.setattr(random, "random", lambda: 0.0)  # the best cell
    ctx = replace(MAP, high_los_cells=[(7, 9), (7, 19)])

    def goal(lives: float) -> tuple[int, int] | None:
        player = _player(lives)
        player.mode = mode
        return mode_goal(player, [player], "blue", ctx, NOW)

    assert (goal(1.0), goal(0.2)) == ((7, 19), (7, 9))


# --- enemies nearly out -------------------------------------------------------


def test_noticed_lives_are_kept_until_noticed_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, enemy = _player(), _enemy(lives=2)
    monkeypatch.setattr(random, "random", lambda: 0.0)
    _update_player_memory(player, [enemy], NOW)
    monkeypatch.setattr(random, "random", lambda: 0.99)
    enemy.final_lives = 1
    late = NOW + boldness.LIVES_KNOWN_TICKS
    _update_player_memory(player, [enemy], late)
    assert boldness.known_lives(player, enemy, late) == 2
    assert boldness.known_lives(player, enemy, late + 1) is None


def test_enemies_known_to_be_nearly_out_are_shot_at_first() -> None:
    player, low, unknown = _player(), _enemy(lives=2), _enemy("scout", lives=1)
    player.player_memory[low.tag_id_key] = {"timestamp": NOW, "lives": 2}
    player.player_memory[unknown.tag_id_key] = {"timestamp": NOW}
    weights = boldness.finish_weights(player, [low, unknown], [3, 3], NOW)
    assert weights == [3 * boldness.FINISH_WEIGHT, 3]
    on_a_map = mechanics._teamwork(player, [player], [low, unknown], [3, 3], MAP, NOW)
    assert on_a_map == weights
    assert mechanics._teamwork(player, [], [low, unknown], [3, 3], None, NOW) == [3, 3]


def test_nothing_is_drawn() -> None:
    player, enemy = _player(), _enemy()
    state = random.getstate()
    boldness.with_depth(player, lambda cell: 0.5, [enemy], MAP, 900)((7, 7))
    boldness.finish_weights(player, [enemy], [1], NOW)
    assert random.getstate() == state


# --- Tag goals ----------------------------------------------------------------


def _tag_goal(player: PlayerState, everyone: list) -> tuple[int, int] | None:
    return _goal_from_action(
        player, everyone, "blue", 7, 14, "tag_player", MAP, NOW, "ticks"
    )


def test_a_tag_goal_is_taken_from_further_forward_or_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(random, "random", lambda: 0.0)
    monkeypatch.setattr(boldness, "DEPTH_WEIGHT", 2.0)  # to beat the walk
    enemy = _enemy()

    def column(lives: float) -> int:
        player = _player(lives)
        player.player_memory[enemy.tag_id_key] = sighting(enemy, NOW)
        goal = _tag_goal(player, [player, enemy])
        assert goal is not None and MAP.can_see(goal, (7, 20))
        return goal[1]

    assert column(0.2) < 14 < column(1.0)


def test_a_player_running_out_does_not_go_looking_for_enemies() -> None:
    assert _tag_goal(_player(0.2), []) is None
    assert _tag_goal(_player(1.0), []) is not None
    assert _tag_goal(_player(0.2, awareness=0), []) is not None
