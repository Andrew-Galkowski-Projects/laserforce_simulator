"""SM5-07: when a player notices an enemy Nuke, and the Call-out that tells it sooner."""

from __future__ import annotations

import random

import pytest

from matches.sim_helpers import nuke_calls
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.pending_events import PendingNuke
from matches.sim_helpers.player_state import PlayerState
from matches.simulation.round_loop import _apply_nuke_reaction_flags

START = 400
FIRST, LAST = nuke_calls.DELAY_TICKS


def _player(role: str, color: str = "blue", **kwargs) -> PlayerState:
    fields = dict(
        tag_id=f"{color}_{role}",
        name=f"{color} {role}",
        team_color=color,
        role=role,
        accuracy=50,
        survival=50,
        starting_lives=15,
        starting_shots=30,
        final_lives=15,
        final_shots=30,
        game_awareness=100,
        player_awareness=100,
        communication=0,
        teamwork=100,
        cell_row=0,
        cell_col=0,
    )
    return PlayerState(**{**fields, **kwargs})


def _nuke() -> PendingNuke:
    return PendingNuke(complete_time=START + 14, player=_player("commander", "red"))


def _reacting(nuke: PendingNuke, players: list, tick: int, ctx=None) -> set[str]:
    everyone = [nuke.player, *players]
    nuke_calls.spread([nuke], everyone, tick, ctx)
    _apply_nuke_reaction_flags(everyone, [nuke])
    return {p.role for p in players if p.reacting_to_nuke}


def test_an_unseen_nuke_is_noticed_after_the_delay() -> None:
    for seed in range(20):
        random.seed(seed)
        nuke, scout = _nuke(), _player("scout")
        first = next(
            t for t in range(START + 1, START + 14) if _reacting(nuke, [scout], t)
        )
        assert START + FIRST <= first <= START + LAST


def test_who_sees_the_commander_reacts_at_once() -> None:
    nuke, scout, heavy = _nuke(), _player("scout"), _player("heavy")
    scout.enemies_in_sight = {nuke.player.tag_id_key}
    assert _reacting(nuke, [scout, heavy], START + 1) == {"scout"}


def test_a_call_out_tells_the_teammates_in_range() -> None:
    nuke, scout = _nuke(), _player("scout", communication=100)
    near, far = _player("heavy", cell_col=3), _player("ammo", cell_col=40)
    scout.enemies_in_sight = {nuke.player.tag_id_key}
    ctx = MapContext.from_dict({"adj": {}, "zone_data": [[1] * 50] * 2})
    assert _reacting(nuke, [scout, near, far], START + 1, ctx) == {"scout", "heavy"}


def test_nobody_calls_what_nobody_sees() -> None:
    nuke = _nuke()
    team = [_player("scout", communication=100), _player("heavy", communication=100)]
    assert _reacting(nuke, team, START + 1) == set()


def test_a_person_in_a_slot_calls_for_themselves() -> None:
    nuke, scout = _nuke(), _player("scout", communication=100, is_live=True)
    scout.enemies_in_sight = {nuke.player.tag_id_key}
    assert _reacting(nuke, [scout, _player("heavy")], START + 1) == {"scout"}


def test_two_nukes_are_noticed_one_by_one() -> None:
    first, second = _nuke(), _nuke()
    scout = _player("scout")
    everyone = [first.player, scout]
    nuke_calls.spread([first], everyone, START + 1, None)
    nuke_calls.spread([first, second], everyone, START + LAST, None)
    assert first.unaware == set()
    assert second.unaware == {scout.tag_id_key}


@pytest.mark.django_db
class TestWholeRound:
    def test_serial_equals_parallel(self) -> None:
        from matches.round_probe import run_probe
        from matches.tests.test_dodge import _syracuse_ctx

        ctx = _syracuse_ctx()
        assert run_probe(ctx, [3, 4], workers=1) == run_probe(ctx, [3, 4], workers=2)
