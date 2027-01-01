"""CAL-09 and MECH-30: why Medics and Heavies ran out of lives early.

Grids from ``test_downed_option``: a cell sees every floor cell in its row and
column. The red shooter stands on (7, 3); (7, 20) is in its sight, (6, 20) is not.
"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

import pytest

from matches.sim_helpers import combat, retag, sighting, support_survival
from matches.sim_helpers.mechanics import medic_passed_over
from matches.sim_helpers.modes import Mode, _wanted_mode
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.resupply_visit import end_visit, visit_step
from matches.sim_helpers.shot import (
    SHOT_KIND_FOLLOW_UP,
    SHOT_KIND_INITIAL,
    SHOT_KIND_OVERWATCH,
    SHOT_KIND_REACTION,
    resolve_shot,
)
from matches.tests.test_downed_option import OPEN, _ctx, _ps, _remember

NOW = 100
SEEN = (7, 20)
UNSEEN = (6, 20)


# --- MECH-30: a Shot needs sight when it lands ----------------------------------


@pytest.mark.parametrize(
    "kind", [SHOT_KIND_INITIAL, SHOT_KIND_FOLLOW_UP, SHOT_KIND_REACTION]
)
@pytest.mark.parametrize("cell, fires", [(SEEN, True), (UNSEEN, False)])
def test_a_shot_is_fired_only_at_a_target_still_in_sight(
    kind: str, cell: tuple[int, int], fires: bool
) -> None:
    shooter = _ps("red_scout_1", "red", (7, 3))
    enemy = _ps("blue_scout_1", "blue", cell)
    before = shooter.final_shots
    resolve_shot(shooter, enemy, NOW, kind=kind, ctx=_ctx(OPEN, [shooter, enemy]))
    assert (shooter.final_shots < before) is fires


def test_overwatch_still_fires_at_a_mover_who_crossed_its_view() -> None:
    shooter = _ps("red_scout_1", "red", (7, 3))
    enemy = _ps("blue_scout_1", "blue", UNSEEN)
    before = shooter.final_shots
    resolve_shot(
        shooter, enemy, NOW, kind=SHOT_KIND_OVERWATCH, ctx=_ctx(OPEN, [shooter, enemy])
    )
    assert shooter.final_shots == before - 1


def test_a_map_less_shot_needs_no_sight() -> None:
    shooter = _ps("red_scout_1", "red", (7, 3))
    enemy = _ps("blue_scout_1", "blue", UNSEEN)
    ctx = _ctx(OPEN, [shooter, enemy])
    ctx.movement_ctx = None
    before = shooter.final_shots
    resolve_shot(shooter, enemy, NOW, kind=SHOT_KIND_INITIAL, ctx=ctx)
    assert shooter.final_shots == before - 1


# --- CAL-09: everyone takes a Resupply at the start -----------------------------


def _team(role: str) -> list[PlayerState]:
    return [
        _ps(f"red_{role}_1", "red", (7, 3), role),
        _ps("red_medic_1", "red", (7, 5), "medic"),
        _ps("red_ammo_1", "red", (7, 6), "ammo"),
    ]


@pytest.mark.parametrize("role", ["commander", "heavy", "scout"])
def test_the_round_opens_on_a_visit_to_the_supports(role: str) -> None:
    team = _team(role)
    assert visit_step(team[0], team, OPEN, 0) == "request"
    assert team[0].visit is not None and team[0].visit.opening


def test_a_full_player_starts_no_visit_later_on() -> None:
    team = _team("scout")
    team[0].final_lives, team[0].final_shots = team[0].max_lives, team[0].max_shots
    assert visit_step(team[0], team, OPEN, 1) is None


@pytest.mark.parametrize("role", ["commander", "heavy", "scout"])
def test_the_opening_visit_ends_after_its_doubles(role: str) -> None:
    team = _team(role)
    player = team[0]
    visit_step(player, team, OPEN, 0)
    need = support_survival.OPENING_DOUBLES[role]
    assert player.visit is not None
    player.visit = replace(player.visit, doubles=need - 1)
    assert visit_step(player, team, OPEN, 10) is not None
    player.visit = replace(player.visit, doubles=need)
    assert visit_step(player, team, OPEN, 11) is None


@pytest.mark.parametrize("role", ["commander", "heavy", "scout"])
def test_the_opening_visit_ends_on_time_without_a_resupply(role: str) -> None:
    team = _team(role)
    visit_step(team[0], team, OPEN, 0)
    last = support_survival.OPENING_MAX_TICKS[role]
    assert visit_step(team[0], team, OPEN, last - 1) is not None
    assert visit_step(team[0], team, OPEN, last) is None


def test_a_player_with_no_supports_starts_no_visit() -> None:
    team = _team("scout")[:1]
    assert visit_step(team[0], team, OPEN, 0) is None


# --- CAL-09: the Medic keeps out of view ----------------------------------------


COVER = support_survival.MEDIC_COVER_FROM_TICK


def _medic(threats: int) -> PlayerState:
    medic = _ps("red_medic_1", "red", (7, 3), "medic")
    medic.known_threats = threats
    return medic


@pytest.mark.parametrize("choice", ["resupply_ally", "tag_player"])
def test_a_medic_in_an_enemys_view_takes_cover(choice: str) -> None:
    assert combat._medic_takes_cover(_medic(1), choice, COVER)
    assert not combat._medic_takes_cover(_medic(0), choice, COVER)


@pytest.mark.parametrize("choice", ["use_special", "request_resupply", "dodge"])
def test_other_choices_stand(choice: str) -> None:
    assert not combat._medic_takes_cover(_medic(1), choice, COVER)


def test_a_medic_keeps_healing_in_the_open_at_the_start() -> None:
    """CAL-16: real Medics are hit most in the first two minutes."""
    assert not combat._medic_takes_cover(_medic(1), "resupply_ally", COVER - 1)
    assert combat._medic_takes_cover(_medic(1), "resupply_ally", COVER)


def test_only_the_medic_takes_cover() -> None:
    scout = _ps("red_scout_1", "red", (7, 3))
    scout.known_threats = 2
    assert not combat._medic_takes_cover(scout, "tag_player", COVER)


def test_plan_action_hides_the_medic(monkeypatch: pytest.MonkeyPatch) -> None:
    medic = _ps("red_medic_1", "red", (7, 3), "medic")
    enemy = _ps("blue_scout_1", "blue", SEEN)
    _remember(medic, enemy, NOW - 1)
    monkeypatch.setattr(support_survival, "IDLE_TRADE_RATE", 0.0)
    monkeypatch.setattr(support_survival, "MEDIC_COVER_FROM_TICK", 0)
    random.seed(1)
    for _ in range(40):
        plans = combat.plan_action(
            medic, [medic, enemy], NOW, OPEN, time_domain="ticks"
        )
        assert not any(p["type"] in ("tag", "resupply_lives") for p in plans)


def test_the_medic_stays_in_defense_when_its_heavy_is_downed() -> None:
    medic = _ps("red_medic_1", "red", (7, 3), "medic")
    ammo = _ps("red_ammo_1", "red", (7, 4), "ammo")
    heavy = _ps("red_heavy", "red", (7, 5), "heavy")
    for support in (medic, ammo):
        _remember(support, heavy, NOW - 1)
        support.player_memory[heavy.tag_id_key]["status"] = "downed"
    assert _wanted_mode(medic, NOW) is Mode.DEFENSE
    assert _wanted_mode(ammo, NOW) is Mode.CONTROL


# --- CAL-09: a Medic is left for another Active enemy ---------------------------


def _shooter_and_medic() -> tuple[PlayerState, PlayerState, PlayerState]:
    shooter = _ps("red_scout_1", "red", (7, 3))
    shooter.player_awareness = 100
    medic = _ps("blue_medic_1", "blue", SEEN, "medic")
    other = _ps("blue_scout_1", "blue", (7, 12))
    _remember(shooter, medic, NOW - 1)
    return shooter, medic, other


def _hit_list(attempts: list[dict[str, Any]]) -> list[str]:
    return [a["defender"].tag_id for a in attempts]


@pytest.mark.parametrize("other_active", [True, False])
def test_a_medic_back_in_sight_is_left_for_another_enemy(other_active: bool) -> None:
    shooter, medic, other = _shooter_and_medic()
    if not other_active:
        other.last_downed_time = NOW - 2
    shots = sighting.sighting_attempts([shooter, medic, other], NOW, OPEN)
    assert _hit_list(shots) == ([] if other_active else ["blue_medic_1"])


@pytest.mark.parametrize("other_active", [True, False])
def test_a_downed_medic_is_left_for_another_enemy(other_active: bool) -> None:
    shooter, medic, other = _shooter_and_medic()
    medic.last_downed_time, medic.last_hit_by = NOW - 8, "red_heavy_1"
    _remember(shooter, medic, NOW - 6)
    if not other_active:
        other.last_downed_time = NOW - 2
    shots = retag.retag_attempts([shooter, medic, other], NOW, OPEN)
    assert _hit_list(shots) == ([] if other_active else ["blue_medic_1"])


def test_only_a_medic_is_passed_over() -> None:
    shooter, medic, other = _shooter_and_medic()
    enemies = [medic, other]
    assert medic_passed_over(shooter, enemies, medic, NOW)
    assert not medic_passed_over(shooter, enemies, other, NOW)
    assert not medic_passed_over(shooter, [medic], medic, NOW)


def test_the_opening_visit_starts_no_cooldown() -> None:
    team = _team("scout")
    player = team[0]
    visit_step(player, team, OPEN, 0)
    end_visit(player, 20, "satisfied")
    assert player.visit is None and player.visit_next_tick == 0
