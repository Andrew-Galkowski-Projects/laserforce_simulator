"""MECH-28: who a player Locks, and holding the aim until the Missile leaves."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from matches.sim_helpers import locks
from matches.sim_helpers.combat import _ACTION_IDX, start_missile_lock
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.pathfinding import build_movement_adjacency
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.shot import (
    SHOT_KIND_FOLLOW_UP,
    SHOT_KIND_INITIAL,
    SHOT_KIND_OVERWATCH,
    SHOT_KIND_REACTION,
    resolve_early_shot,
    resolve_shot,
)
from matches.sim_helpers.time_constants import LOCK_TICKS
from matches.sim_helpers.weights import _get_heavy_weights
from matches.simulation import BatchSimulator
from matches.tests.test_downed_option import OPEN, _ctx, _ps

NOW = 100
#: Down this long: Taggable again, not Active yet.
IN_WINDOW = NOW - 10


def _pair(*, downed: bool = True) -> tuple[PlayerState, PlayerState]:
    """A red Heavy with missiles and a blue Scout in its sight, in its Reset window."""
    locker = _ps("red_heavy", "red", (7, 10), "heavy")
    target = _ps("blue_scout_1", "blue", (7, 14))
    locker.player_id, target.player_id, locker.final_missiles = 1, 2, 5
    target.last_downed_time = IN_WINDOW if downed else None
    assert target.is_taggable_at(NOW) and target.is_active_at(NOW) is not downed
    return locker, target


def _roll(monkeypatch: pytest.MonkeyPatch, value: float) -> None:
    monkeypatch.setattr("random.random", lambda: value)


# --- the target ---------------------------------------------------------------


def test_a_target_in_its_reset_window_comes_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _roll(monkeypatch, 0.0)
    _, downed = _pair()
    up = _ps("blue_scout_2", "blue", (7, 12))
    for _ in range(20):
        assert locks.lock_target([up, downed], NOW, OPEN) is downed


@pytest.mark.parametrize("roll, locked", [(0.0, True), (0.99, False)])
def test_an_active_target_is_seldom_locked(
    monkeypatch: pytest.MonkeyPatch, roll: float, locked: bool
) -> None:
    _roll(monkeypatch, roll)
    _, up = _pair(downed=False)
    assert locks.lock_target([up], NOW, OPEN) is (up if locked else None)


def test_nobody_in_sight_draws_nothing() -> None:
    state = random.getstate()
    assert locks.lock_target([], NOW, OPEN) is None
    assert random.getstate() == state


@pytest.mark.parametrize("off, ctx", [(True, OPEN), (False, None)])
def test_without_the_rule_any_target_is_locked(
    monkeypatch: pytest.MonkeyPatch, off: bool, ctx: MapContext | None
) -> None:
    """Switched off, or on a map-less round."""
    monkeypatch.setattr(locks, "LOCK_LIKE_PLAYERS", not off)
    _roll(monkeypatch, 0.99)
    locker, up = _pair(downed=False)
    assert locks.lock_target([up], NOW, ctx) is up
    assert not locks.keeps(locker, _pair()[1], NOW, ctx)


def test_the_heavy_goes_for_missiles_less_on_a_map() -> None:
    def weight(on_a_map: bool) -> int:
        heavy, _ = _pair()
        heavy.known_threats = 0 if on_a_map else None
        w = _get_heavy_weights(heavy, _ACTION_IDX, [0] * 10, [heavy], NOW)
        return w[_ACTION_IDX["missile_player"]]

    assert 0 < weight(True) < weight(False)


# --- the aim ------------------------------------------------------------------


@pytest.mark.parametrize(
    "downed, live, kept",
    [(True, False, True), (False, False, False), (True, True, False)],
)
def test_which_locks_are_kept(downed: bool, live: bool, kept: bool) -> None:
    locker, target = _pair(downed=downed)
    locker.is_live = live
    ctx = _ctx(OPEN, [locker, target])
    lock = start_missile_lock(locker, target, NOW, OPEN, ctx=ctx)
    assert lock is not None and lock.kept is kept
    assert locks.aims(locker, ctx) is kept


def test_a_player_with_no_lock_does_not_aim() -> None:
    locker, target = _pair()
    assert not locks.aims(locker, _ctx(OPEN, [locker, target]))


@pytest.mark.parametrize(
    "kind",
    [SHOT_KIND_INITIAL, SHOT_KIND_FOLLOW_UP, SHOT_KIND_REACTION, SHOT_KIND_OVERWATCH],
)
@pytest.mark.parametrize("downed", [True, False])
def test_a_kept_lock_holds_every_shot(kind: str, downed: bool) -> None:
    locker, target = _pair(downed=downed)
    other = _ps("blue_scout_2", "blue", (7, 12))
    ctx = _ctx(OPEN, [locker, target, other])
    start_missile_lock(locker, target, NOW, OPEN, ctx=ctx)
    shots = locker.final_shots
    resolve_shot(locker, other, NOW, kind=kind, ctx=ctx)
    assert locks.aims(locker, ctx) is downed
    assert (locker.final_shots == shots) is downed


def test_a_kept_lock_holds_an_early_shot() -> None:
    locker, target = _pair()
    ctx = _ctx(OPEN, [locker, target])
    start_missile_lock(locker, target, NOW, OPEN, ctx=ctx)
    assert resolve_early_shot(locker, target, NOW, ctx) is False
    assert locks.aims(locker, ctx)


def test_a_kept_lock_becomes_a_missile() -> None:
    locker, target = _pair()
    ctx = _ctx(OPEN, [locker, target])
    start_missile_lock(locker, target, NOW, OPEN, ctx=ctx)
    for tick in range(NOW + 1, NOW + 1 + LOCK_TICKS):
        BatchSimulator()._advance_missile_locks(tick, ctx)
    assert locker.final_missiles == 4 and not ctx.missile_locks


# --- keeping the target in sight ----------------------------------------------

#: A wall on column 5 but for row 0: (0, 5) sees both sides.
_GRID = [[1] * 11 for _ in range(3)]
_GRID[1][5] = _GRID[2][5] = 0


def _walled() -> MapContext:
    cells = [(r, c) for r in range(3) for c in range(11) if _GRID[r][c]]

    def key(cell: tuple[int, int]) -> str:
        return f"{cell[0]},{cell[1]}"

    def sees(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return (a[1] < 5) == (b[1] < 5) or 5 in (a[1], b[1])

    return replace(
        OPEN,
        zone_data=_GRID,
        adj=build_movement_adjacency(_GRID),
        sight_data={
            key(a): frozenset(key(b) for b in cells if sees(a, b)) for a in cells
        },
    )


@pytest.mark.parametrize(
    "here, there, reach, step",
    [
        ((0, 4), (2, 8), 2, (0, 5)),  # one step round the corner
        ((2, 1), (2, 8), 2, None),  # too far
        ((0, 4), (2, 3), 2, None),  # still in sight
    ],
)
def test_the_step_that_brings_a_target_back(
    here: tuple[int, int],
    there: tuple[int, int],
    reach: int,
    step: tuple[int, int] | None,
) -> None:
    locker, target = _pair()
    locker.cell_row, locker.cell_col = here
    target.cell_row, target.cell_col = there
    assert locks.sight_step(locker, target, reach, _walled()) == step


def test_the_locker_takes_that_step() -> None:
    locker, target = _pair()
    walled = _walled()
    locker.cell_row, locker.cell_col = 0, 4
    target.cell_row, target.cell_col = 2, 3
    ctx = _ctx(walled, [locker, target])
    lock = start_missile_lock(locker, target, NOW, walled, ctx=ctx)
    target.cell_col = 8
    locker.move_carry = 1.0
    BatchSimulator()._follow_aim(lock, [locker, target], NOW, walled)
    assert (locker.cell_row, locker.cell_col) == (0, 5)
    assert locker.movement_trail == [((0, 4), (0, 5), NOW)]
