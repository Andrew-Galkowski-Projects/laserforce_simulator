"""MECH-27: the Field of view (``sim_helpers.field_of_view``).

Grid from ``test_downed_option``: a cell sees every floor cell in its row and column.
The red looker stands on (7, 10): (7, 20) is to its right, (7, 3) to its left.
"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

import pytest

from matches.sim_helpers import field_of_view as fov
from matches.sim_helpers import shot, skill
from matches.sim_helpers.combat import _get_los_targets, _spotted_targets
from matches.sim_helpers.player_state import PlayerState
from matches.simulation import BatchSimulator, entrypoints
from matches.tests.test_downed_option import OPEN, _ctx, _ps, _remember

NOW = 100
RIGHT, DOWN, LEFT = 0, 90, 180


def _pair(
    heading: int | None = RIGHT, cell: tuple[int, int] = (7, 20)
) -> tuple[PlayerState, PlayerState]:
    looker = _ps("red_scout_1", "red", (7, 10))
    enemy = _ps("blue_scout_1", "blue", cell)
    looker.heading = heading
    return looker, enemy


def _never(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fov, "GLANCE_CHANCE", 0.0)


# --- the cone -------------------------------------------------------------------


@pytest.mark.parametrize(
    "heading, cell, seen",
    [
        (RIGHT, (7, 20), True),
        (LEFT, (7, 20), False),
        (DOWN, (12, 10), True),
        (DOWN, (2, 10), False),
        (350, (7, 20), True),  # over the 0 / 360 seam
        (LEFT, (7, 10), True),  # the same cell
        (None, (7, 3), True),  # no heading yet: all round
    ],
)
def test_the_cone(heading: int | None, cell: tuple[int, int], seen: bool) -> None:
    looker, _ = _pair(heading)
    assert fov.in_cone(looker, cell, OPEN) is seen


def test_the_cone_is_as_wide_as_the_constant() -> None:
    looker, _ = _pair(fov.CONE_DEGREES // 2)
    assert fov.in_cone(looker, (7, 20), OPEN)
    looker.heading = fov.CONE_DEGREES // 2 + 1
    assert not fov.in_cone(looker, (7, 20), OPEN)


def test_an_enemy_right_behind_is_noticed() -> None:
    looker, _ = _pair(LEFT)
    looker_ctx = type("Ctx", (), {"feet_per_square": fov.CLOSE_FEET})
    assert fov.in_cone(looker, (7, 11), looker_ctx)
    assert not fov.in_cone(looker, (7, 12), looker_ctx)


def test_a_persons_slot_sees_all_round() -> None:
    looker, enemy = _pair(LEFT)
    looker.is_live = True
    assert fov.in_cone(looker, (7, 20), OPEN)
    assert fov.spot(looker, [enemy], OPEN) == [enemy]
    fov.face(looker, enemy, NOW)
    assert looker.heading == LEFT


# --- spotting -------------------------------------------------------------------


def test_an_enemy_behind_is_not_spotted_and_cannot_be_picked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _never(monkeypatch)
    looker, enemy = _pair(LEFT)
    assert fov.spot(looker, [enemy], OPEN) == []
    assert _get_los_targets(looker, [enemy], OPEN) == [enemy]
    assert _spotted_targets(looker, [enemy], OPEN) == []


def test_a_spotted_enemy_stays_spotted_until_it_leaves_sight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _never(monkeypatch)
    looker, enemy = _pair(RIGHT)
    assert fov.spot(looker, [enemy], OPEN) == [enemy]
    looker.heading = LEFT
    assert fov.spot(looker, [enemy], OPEN) == [enemy]
    fov.spot(looker, [], OPEN)
    assert fov.spot(looker, [enemy], OPEN) == []


def test_a_glance_notices_an_enemy_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    looker, enemy = _pair(LEFT)
    monkeypatch.setattr(fov, "GLANCE_CHANCE", 1.0)
    looker.player_awareness = 100
    assert fov.spot(looker, [enemy], OPEN) == [enemy]
    looker.spotted.clear()
    looker.player_awareness = 0
    assert fov.spot(looker, [enemy], OPEN) == []


def test_teammates_are_always_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    _never(monkeypatch)
    looker, _ = _pair(LEFT)
    mate = _ps("red_medic_1", "red", (7, 20), "medic")
    assert fov.spot(looker, [mate], OPEN) == [mate]
    assert looker.spotted == set()


# --- the heading ----------------------------------------------------------------


def _turn(player: PlayerState, tick: int = NOW) -> int | None:
    fov.turn(player, tick, OPEN)
    return player.heading


def test_a_walker_looks_where_it_goes() -> None:
    looker, _ = _pair(LEFT)
    looker.looked_from = (7, 10)
    looker.cell_row = 9
    assert _turn(looker) == DOWN


def test_a_standing_player_looks_at_the_enemy_it_remembers() -> None:
    looker, enemy = _pair(LEFT)
    looker.looked_from = (7, 10)
    _remember(looker, enemy, NOW - 2)
    assert _turn(looker) == RIGHT


def test_a_standing_player_who_knows_nobody_looks_at_the_open_side() -> None:
    looker, _ = _pair(LEFT)  # 19 columns to its right, 10 to its left
    looker.looked_from = (7, 10)
    assert _turn(looker) == RIGHT


def test_a_shooter_keeps_facing_its_target_for_a_moment() -> None:
    looker, enemy = _pair(LEFT)
    looker.looked_from = (7, 10)
    fov.face(looker, enemy, NOW)
    looker.cell_row = 9
    assert _turn(looker, NOW + fov.FACE_TICKS - 1) == RIGHT
    looker.cell_row = 11
    assert _turn(looker, NOW + fov.FACE_TICKS) == DOWN


def test_the_trail_leaves_out_small_turns() -> None:
    looker, _ = _pair(LEFT)
    for tick, heading in ((1, 40), (2, 40 + fov.TRAIL_STEP - 1), (3, 100)):
        looker.heading, looker.facing_until = heading, 10
        fov.turn(looker, tick, OPEN)
    assert looker.heading_trail == [(1, 40), (3, 100)]


def test_the_trail_has_a_shot_at_its_own_tick_once() -> None:
    looker, enemy = _pair(LEFT)
    fov.turn(looker, NOW, OPEN)
    fov.face(looker, enemy, NOW)
    assert looker.heading_trail == [(NOW, looker.heading)]


# --- shots ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "heading, hit, share",
    [
        (RIGHT, False, 1.0),
        (LEFT, True, fov.UNSEEN_HIT_REACTION),
        (LEFT, False, fov.UNSEEN_MISS_REACTION),
    ],
)
def test_an_unseen_attacker_gets_fewer_reactions(
    heading: int, hit: bool, share: float
) -> None:
    defender, attacker = _pair(heading)
    assert fov.reaction_share(defender, attacker, hit, OPEN) == share


def test_a_hit_turns_the_tagged_player_round(monkeypatch: pytest.MonkeyPatch) -> None:
    defender, attacker = _pair(LEFT)
    attacker.heading = LEFT
    monkeypatch.setattr(shot.random, "randint", lambda a, b: 1)
    ctx = _ctx(OPEN, [defender, attacker])
    shot.resolve_shot(attacker, defender, NOW, kind="initial", ctx=ctx)
    assert defender.heading == RIGHT
    assert defender.spotted == {attacker.tag_id_key}


def _trades(players: list[PlayerState], tick: int = NOW, **kwargs: Any) -> list:
    return [
        (a["attacker"].tag_id, a["defender"].tag_id)
        for a in fov.trade_attempts(players, tick, OPEN, _get_los_targets, **kwargs)
    ]


@pytest.fixture
def sure_shot(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second tick in the cone always draws a Shot, the first never."""
    monkeypatch.setattr(fov, "TRADE_RAMP", (0.0, 1.0))
    monkeypatch.setattr(skill, "hesitation_chance", lambda player: 0.0)


def test_an_enemy_who_stays_in_the_cone_is_shot_at(sure_shot: None) -> None:
    pair = _pair(RIGHT)
    assert _trades(list(pair)) == []
    assert _trades(list(pair), NOW + 1) == [("red_scout_1", "blue_scout_1")]


def test_leaving_the_cone_starts_the_count_again(sure_shot: None) -> None:
    looker, enemy = _pair(RIGHT)
    _trades([looker, enemy])
    looker.heading = LEFT
    assert _trades([looker, enemy], NOW + 1) == []
    looker.heading = RIGHT
    assert _trades([looker, enemy], NOW + 2) == []


def test_who_does_not_trade(sure_shot: None) -> None:
    looker, enemy = _pair(RIGHT)
    _trades([looker, enemy])
    assert _trades([looker, enemy], NOW + 1, busy={id(looker)}) == []
    looker.final_shots = 0
    assert _trades([looker, enemy], NOW + 2) == []
    looker.final_shots, looker.last_shot_time = 5, NOW + 3
    assert _trades([looker, enemy], NOW + 3) == []
    enemy.last_downed_time = NOW + 3
    assert _trades([looker, enemy], NOW + 6) == []


def test_switched_off_it_draws_no_rng(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fov, "FIELD_OF_VIEW", False)
    looker, enemy = _pair(LEFT)
    state = random.getstate()
    assert fov.spot(looker, [enemy], OPEN) == [enemy]
    assert _spotted_targets(looker, [enemy], OPEN) == [enemy]
    assert _trades([looker, enemy]) == []
    fov.turn(looker, NOW, OPEN)
    assert looker.heading == LEFT and looker.heading_trail == []
    assert random.getstate() == state


# --- a whole round --------------------------------------------------------------


def test_a_seeded_round_plays_the_same_twice_and_everyone_turns() -> None:
    floor = replace(
        OPEN,
        zone_data=[[1] * 30] * 15,
        spawn_cells={"red": (7, 0), "blue": (7, 29), "neutral": (0, 15)},
    )

    def play() -> list[Any]:
        stats = {s: 50 for s in entrypoints._SIMULATION_STATS}
        side = [
            (role, entrypoints._PlayerData(i, role, stats))
            for i, role in enumerate(("scout", "heavy", "medic"))
        ]
        random.seed(7)
        result, red, blue = BatchSimulator()._simulate_round(
            side, side, movement_ctx=floor
        )
        return [result, *(p.heading_trail for p in red + blue)]

    first = play()
    assert first == play()
    assert all(first[1:])
