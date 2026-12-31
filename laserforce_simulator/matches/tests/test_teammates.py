"""MECH-14: Status calls, Cover, and the Ammo looking after the Heavy."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from matches.sim_helpers import support_survival, teammates
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.mechanics import choose_tag_target
from matches.sim_helpers.pathfinding import choose_goal_cell
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.teammates import Cover, StatusCall
from matches.sim_helpers.time_constants import RESPAWN_TICKS
from matches.tests.test_downed_option import OPEN, _ps

NOW = 100


def _roll(monkeypatch: pytest.MonkeyPatch, value: float) -> None:
    monkeypatch.setattr("random.random", lambda: value)


def _scout(*, lives: int = 30, shots: int = 60) -> PlayerState:
    scout = _ps("red_scout_1", "red", (7, 10))
    scout.final_lives, scout.final_shots = lives, shots
    return scout


def say_status(mate: PlayerState, *hearers: PlayerState, tick: int = NOW) -> None:
    """Every one of *hearers* heard *mate* say how it is doing."""
    call = StatusCall(
        teammates.lives_share(mate),
        teammates.shots_share(mate),
        teammates._cell(mate),
        False,
        tick,
    )
    for hearer in hearers:
        hearer.status_calls[mate.tag_id_key] = call


def _call(*, lives: float = 0.2, shots: float = 1.0, tick: int = NOW) -> StatusCall:
    return StatusCall(lives, shots, (7, 10), False, tick)


# --- the call -----------------------------------------------------------------


@pytest.mark.parametrize(
    "lives, shots, called",
    [(10, 60, True), (30, 30, True), (11, 31, False)],
)
def test_a_player_says_when_it_is_low(
    monkeypatch: pytest.MonkeyPatch, lives: int, shots: int, called: bool
) -> None:
    _roll(monkeypatch, 0.0)
    scout, mate = _scout(lives=lives, shots=shots), _ps("red_ammo", "red", (7, 3))
    enemy = _ps("blue_ammo", "blue", (7, 4))
    assert teammates.call_status(scout, [scout, mate, enemy], OPEN, NOW) is called
    expected = StatusCall(lives / 30, shots / 60, (7, 10), False, NOW)
    assert mate.status_calls == ({"red_scout_1": expected} if called else {})
    assert enemy.status_calls == {}


def test_only_a_commander_says_it_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    _roll(monkeypatch, 0.0)
    mate = _ps("red_ammo", "red", (7, 3), "ammo")
    commander = _ps("red_commander", "red", (7, 10), "commander")
    scout = _scout()
    for player in (commander, scout):
        player.final_lives, player.final_shots = player.max_lives, player.max_shots
        player.last_downed_time = NOW - 2
        teammates.call_status(player, [commander, scout, mate], OPEN, NOW)
    assert list(mate.status_calls) == ["red_commander"]
    assert mate.status_calls["red_commander"].down


def test_a_player_repeats_itself_only_after_a_while(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _roll(monkeypatch, 0.0)
    scout, mate = _scout(lives=5), _ps("red_ammo", "red", (7, 3))
    later = NOW + teammates.CALL_EVERY_TICKS
    said = [
        teammates.call_status(scout, [scout, mate], OPEN, tick)
        for tick in (NOW, NOW + 1, later - 1, later)
    ]
    assert said == [True, False, False, True]


@pytest.mark.parametrize("off, ctx, lives", [(True, OPEN, 5), (False, None, 5)])
def test_no_call_and_no_draw(
    monkeypatch: pytest.MonkeyPatch, off: bool, ctx: MapContext | None, lives: int
) -> None:
    """Switched off, or on a map-less round."""
    monkeypatch.setattr(teammates, "LOOK_AFTER", not off)
    scout, state = _scout(lives=lives), random.getstate()
    assert not teammates.call_status(scout, [scout], ctx, NOW)
    assert random.getstate() == state


def test_a_healthy_player_draws_nothing() -> None:
    scout, state = _scout(), random.getstate()
    assert not teammates.call_status(scout, [scout], OPEN, NOW)
    assert random.getstate() == state


def test_a_quiet_player_is_not_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    _roll(monkeypatch, 0.99)
    scout, mate = _scout(lives=5), _ps("red_ammo", "red", (7, 3))
    assert not teammates.call_status(scout, [scout, mate], OPEN, NOW)
    assert mate.status_calls == {} and scout.status_called is None


def test_a_call_is_forgotten() -> None:
    scout, mate = _scout(), _ps("red_ammo", "red", (7, 3))
    mate.status_calls["red_scout_1"] = call = _call()
    last = NOW + teammates.CALL_TICKS
    assert teammates.heard(mate, scout, last) is call
    assert teammates.heard(mate, scout, last + 1) is None
    scout.final_lives = 0
    assert teammates.heard(mate, scout, NOW) is None


# --- Cover --------------------------------------------------------------------


def test_the_enemy_who_threatens_a_low_teammate_is_shot_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heavy = _ps("red_heavy", "red", (7, 3), "heavy")
    scout = _scout(lives=5)
    threat = _ps("blue_scout_1", "blue", (7, 14))
    other = _ps("blue_scout_2", "blue", (2, 3))
    ctx = replace(OPEN, sight_data={"7,14": frozenset({"7,10"}), "2,3": frozenset()})
    everyone = [heavy, scout, threat, other]
    args = (heavy, everyone, [threat, other], [2, 2], ctx, NOW)
    assert teammates.cover_weights(*args) == [2, 2]
    heavy.status_calls["red_scout_1"] = _call()
    assert teammates.cover_weights(*args) == [2 * teammates.COVER_WEIGHT, 2]
    monkeypatch.setattr(teammates, "COVER_WEIGHT", 1e9)
    seen = lambda actor, candidates, _ctx: candidates
    assert choose_tag_target(heavy, everyone, NOW, ctx, los_filter=seen) is threat


def test_a_call_about_shots_needs_no_cover() -> None:
    heavy, scout = _ps("red_heavy", "red", (7, 3), "heavy"), _scout()
    threat = _ps("blue_scout_1", "blue", (7, 14))
    heavy.status_calls["red_scout_1"] = _call(lives=1.0, shots=0.1)
    args = (heavy, [heavy, scout, threat], [threat], [2], OPEN, NOW)
    assert teammates.cover_weights(*args) == [2]


def _corner() -> MapContext:
    """The open map, where nobody at (7, 3) sees (7, 10), but (7, 8) does."""
    return replace(
        OPEN, sight_data={"7,3": frozenset(), "7,10": frozenset({"7,8", "7,10"})}
    )


@pytest.mark.parametrize("role, goes", [("heavy", True), ("ammo", False)])
def test_a_heavy_goes_to_cover_a_teammate_nearby(
    monkeypatch: pytest.MonkeyPatch, role: str, goes: bool
) -> None:
    monkeypatch.setattr(teammates, "COVER_CHANCE", 1.0)
    player, scout = _ps(f"red_{role}", "red", (7, 3), role), _scout(lives=5)
    player.status_calls["red_scout_1"] = _call()
    goal = teammates.cover_goal(player, [player, scout], _corner(), NOW)
    assert goal in ({(7, 8), (7, 10)} if goes else {None})
    if goes:
        assert player.cover == Cover("red_scout_1", NOW, goal)
        assert teammates.cover_goal(player, [player, scout], _corner(), NOW + 1) == goal
        assert (
            choose_goal_cell(
                player,
                [player, scout],
                _corner().spawn_cells,
                _corner(),
                "tag_player",
                NOW,
                time_domain="ticks",
            )
            == goal
        )


def test_the_cover_stays_while_the_teammate_keeps_calling() -> None:
    heavy, scout = _ps("red_heavy", "red", (7, 8), "heavy"), _scout(lives=5)
    heavy.cover = Cover("red_scout_1", NOW - 10, (7, 8))
    heavy.status_calls["red_scout_1"] = _call()
    everyone, late = [heavy, scout], NOW + teammates.CALL_TICKS + 1
    assert teammates.cover_goal(heavy, everyone, OPEN, NOW) == (7, 8)
    assert teammates.cover_goal(heavy, everyone, OPEN, late) is None


@pytest.mark.parametrize("why", ["sees it", "far away", "low itself", "says no"])
def test_a_scout_stays_out_of_it(monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    monkeypatch.setattr(teammates, "COVER_CHANCE", 0.0 if why == "says no" else 1.0)
    if why == "far away":
        monkeypatch.setattr(teammates, "COVER_FEET", 5.0)
    player, scout = _ps("red_scout_2", "red", (7, 3)), _scout(lives=5)
    if why == "low itself":
        player.final_lives = 5
    player.status_calls["red_scout_1"] = _call()
    ctx = OPEN if why == "sees it" else _corner()
    assert teammates.cover_goal(player, [player, scout], ctx, NOW) is None


# --- the Ammo -----------------------------------------------------------------


def test_the_ammo_goes_by_what_it_sees_or_heard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ammo, scout = _ps("red_ammo", "red", (7, 3), "ammo"), _scout(shots=30)
    assert teammates.needs(ammo, [scout], OPEN, NOW) == [(scout, 0.5, (7, 10))]
    ctx = _corner()
    assert teammates.needs(ammo, [scout], ctx, NOW) == []
    ammo.status_calls["red_scout_1"] = _call(shots=0.3)
    scout.cell_row = 5
    assert teammates.needs(ammo, [scout], ctx, NOW) == [(scout, 0.3, (7, 10))]
    monkeypatch.setattr(teammates, "LOOK_AFTER", False)
    assert teammates.needs(ammo, [scout], ctx, NOW) == [(scout, 0.5, (5, 10))]


def _backline() -> tuple[PlayerState, PlayerState, PlayerState, PlayerState]:
    """An Ammo that sees its Medic; a Heavy only the Ammo sees; and the Commander."""
    ammo = _ps("red_ammo", "red", (7, 3), "ammo")
    medic = _ps("red_medic", "red", (7, 2), "medic")
    heavy = _ps("red_heavy", "red", (7, 8), "heavy")
    commander = _ps("red_commander", "red", (7, 14), "commander")
    return ammo, medic, heavy, commander


@pytest.mark.parametrize("how", ["called", "seen", "eliminated"])
def test_the_heavy_is_resupplied_for_free_while_the_commander_is_down(how: str) -> None:
    team = ammo, medic, heavy, commander = _backline()
    ctx = replace(
        OPEN, sight_data={"7,3": frozenset({"7,2", "7,8"}), "7,8": frozenset({"7,3"})}
    )

    def allowed(tick: int = NOW, to: PlayerState = heavy) -> bool:
        return support_survival.hold_allows(ammo, to, list(team), tick, ctx)

    assert not allowed()
    if how == "called":
        ammo.status_calls["red_commander"] = replace(_call(), down=True)
    elif how == "seen":
        ammo.player_memory["red_commander"] = {"status": "downed", "timestamp": NOW}
    else:
        commander.final_lives = 0
    assert allowed()
    if how != "eliminated":
        assert not allowed(NOW + RESPAWN_TICKS)


def test_the_free_heavy_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    ammo, _, heavy, commander = team = _backline()
    commander.final_lives = 0
    assert teammates.heavy_for_free(ammo, heavy, list(team), NOW)
    monkeypatch.setattr(teammates, "FREE_HEAVY", False)
    assert not teammates.heavy_for_free(ammo, heavy, list(team), NOW)
