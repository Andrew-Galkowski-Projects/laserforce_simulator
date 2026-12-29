"""MECH-08 Early shot, MECH-15 opening events, MOVE-05 one player per Cell and
SM5-08 Pace: pure-unit tests on hand-built ``PlayerState`` + ``MapContext``."""

from __future__ import annotations

import random
from unittest.mock import patch

import pytest

from matches.sim_helpers import engagement, pace
from matches.sim_helpers.combat import _early_shot_target, plan_action
from matches.sim_helpers.event_log import EventLog
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.map_loader import build_movement_adjacency
from matches.sim_helpers.pathfinding import astar_advance_cached, squares_this_tick
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.round_context import RoundContext
from matches.sim_helpers.shot import resolve_early_shot
from matches.sim_helpers.spawn_assigner import spread_shared_cells
from matches.sim_helpers.time_constants import NOT_TARGETABLE_TICKS
from matches.simulation import BatchSimulator

ROSTER = ("commander", "heavy", "scout", "scout", "ammo", "medic")


class _Model:
    """A Player stand-in: every stat at one value."""

    def __init__(self, pid: int, stat: int = 50) -> None:
        self.id, self.name, self.stat = pid, f"P{pid}", stat

    def stat_for_simulation(self, stat_name: str, role: str) -> int:
        return self.stat


def _roster(first_id: int) -> list:
    return [(role, _Model(first_id + i)) for i, role in enumerate(ROSTER)]


def _ps(role: str = "scout", team: str = "red", **kwargs) -> PlayerState:
    values = dict(
        tag_id=f"{team}_{role}",
        name=f"{team} {role}",
        team_color=team,
        role=role,
        accuracy=50,
        survival=50,
        starting_lives=10,
        starting_shots=20,
        final_lives=10,
        final_shots=20,
        cell_row=0,
        cell_col=0,
    )
    return PlayerState(**{**values, **kwargs})


def _open_map(rows: int, cols: int, pools: dict | None = None) -> MapContext:
    """An all-floor map where every Cell sees every Cell."""
    zone_data = [[1] * cols for _ in range(rows)]
    keys = frozenset(f"{r},{c}" for r in range(rows) for c in range(cols))
    return MapContext(
        adj=build_movement_adjacency(zone_data),
        spawn_cells={"red": (0, 0), "blue": (rows - 1, cols - 1)},
        zone_data=zone_data,
        sight_data={k: keys for k in keys},
        base_sight_data={},
        cell_los_counts={k: len(keys) for k in keys},
        high_los_cells=[],
        strong_spots=[],
        wall_meta={},
        team_spawn_pools=pools or {},
    )


def _ctx(events: EventLog, ctx_map: MapContext | None = None) -> RoundContext:
    return RoundContext(
        events=events,
        pending_nukes=[],
        pending_followups=[],
        pending_reactions=[],
        all_alive=[],
        movement_ctx=ctx_map,
    )


def _play(ctx_map: MapContext | None, seed: int = 7) -> tuple[list, list]:
    random.seed(seed)
    events: list = []
    with patch.object(BatchSimulator, "ROUND_TICKS", 400):
        _, reds, blues = BatchSimulator()._simulate_round(
            _roster(1), _roster(11), event_log=events, movement_ctx=ctx_map
        )
    return events, reds + blues


class TestGameStart:
    def test_a_map_round_opens_with_every_players_cell_and_resources(self) -> None:
        events, players = _play(_open_map(12, 12))
        opening = events[: len(players)]
        assert [e["event_type"] for e in opening] == ["game_start"] * 12
        assert [e["actor_id"] for e in opening] == [p.player_id for p in players]
        assert all(e["timestamp"] == 0 and e["target_id"] is None for e in opening)
        for event, player in zip(opening, players):
            meta = event["metadata"]
            start = (
                player.movement_trail[0][0]
                if player.movement_trail
                else (player.cell_row, player.cell_col)
            )
            assert (meta["cell_row"], meta["cell_col"]) == start
            assert meta["actor_lives"] == player.starting_lives
            assert meta["actor_shots"] == player.starting_shots
            assert (meta["sp"], meta["actor_points"]) == (0, 0)
        assert opening[0]["metadata"]["actor_missiles"] == 5  # the Commander

    def test_a_mapless_round_has_no_cell(self) -> None:
        events, _ = _play(None)
        assert events[0]["event_type"] == "game_start"
        assert events[0]["metadata"]["cell_row"] is None
        assert events[0]["description"] == "P1 starts"

    def test_a_null_log_records_nothing(self) -> None:
        log = EventLog(persist=False)
        log.game_start(_ps())
        assert len(log) == 0


class TestOnePlayerPerCell:
    @pytest.mark.parametrize("seed", range(3))
    def test_no_two_players_end_a_tick_on_one_cell(self, seed: int) -> None:
        """Cells are read off the opening events and trails, tick by tick, on a map
        with no spawn pool (the whole team would start on its base)."""
        events, players = _play(_open_map(9, 9), seed)
        cells = {
            e["actor_id"]: (e["metadata"]["cell_row"], e["metadata"]["cell_col"])
            for e in events
            if e["event_type"] == "game_start"
        }
        assert len(set(cells.values())) == 12
        moves: dict[int, list] = {}
        for p in players:
            for _, end, tick in p.movement_trail:
                moves.setdefault(tick, []).append((p, end))
        assert moves
        for tick in range(400):
            for p, end in moves.get(tick, []):
                cells[p.player_id] = end
            living = [
                cells[p.player_id] for p in players if p.was_eliminated_at >= tick
            ]
            assert len(set(living)) == len(living), tick

    ROW = build_movement_adjacency([[1] * 8])

    @pytest.mark.parametrize(
        "steps, taken, end",
        [
            (3, set(), 3),
            (3, {3}, 2),  # stops short
            (3, {2, 3}, 1),
            (1, {1}, 2),  # nothing short of it: steps past
            (1, {1, 2}, 3),
            (1, {1, 2, 3}, 0),  # three deep: waits
        ],
    )
    def test_where_a_blocked_advance_ends(
        self, steps: int, taken: set, end: int
    ) -> None:
        player = _ps()
        occupied = {(0, c) for c in taken}
        cell = astar_advance_cached(
            player, (0, 0), (0, 7), self.ROW, steps, occupied=occupied
        )
        assert cell == (0, end)
        assert player._last_step_cells == [(0, c) for c in range(1, end + 1)]
        # The committed route goes on from there.
        assert astar_advance_cached(player, cell, (0, 7), self.ROW, 1) == (0, end + 1)

    def test_squares_stepped_past_are_owed(self) -> None:
        ctx_map = _open_map(1, 8)
        mover, other = _ps(speed=50, move_carry=0.25), _ps("medic", cell_col=1)
        sim = BatchSimulator()
        sim._move_player_in_memory(mover, 0, (0, 7), ctx_map, 1, [mover, other])
        assert (mover.cell_col, mover.move_carry) == (2, -1.0)
        # 0.75 squares a tick: two ticks pay the debt before it walks again.
        assert [squares_this_tick(mover, ctx_map) for _ in range(3)] == [0, 0, 1]

    def test_a_player_beside_an_occupied_goal_has_arrived(self) -> None:
        ctx_map = _open_map(1, 3)
        mover, other = _ps(cell_col=1, move_carry=0.5), _ps("medic", cell_col=2)
        mover._committed_goal = ((0, 2), False, 9999)
        BatchSimulator()._move_player_in_memory(
            mover, 0, (0, 2), ctx_map, 1, [mover, other]
        )
        assert mover.cell_col == 1
        assert mover._committed_goal == ((0, 1), False, 9999)

    def test_an_eliminated_player_blocks_nobody(self) -> None:
        ctx_map = _open_map(1, 3)
        mover, out = _ps(move_carry=0.5), _ps("medic", cell_col=1, final_lives=0)
        BatchSimulator()._move_player_in_memory(
            mover, 0, (0, 2), ctx_map, 1, [mover, out]
        )
        assert mover.cell_col == 1

    def test_shared_spawns_spread_to_the_nearest_floor(self) -> None:
        adj = build_movement_adjacency([[1, 0, 1], [1, 1, 1]])
        players = [_ps() for _ in range(3)]
        spread_shared_cells(players, adj)
        assert [(p.cell_row, p.cell_col) for p in players] == [(0, 0), (1, 0), (1, 1)]

    def test_a_shared_spawn_off_the_floor_stays(self) -> None:
        players = [_ps(cell_row=5), _ps(cell_row=5), _ps(cell_row=None)]
        spread_shared_cells(players, build_movement_adjacency([[1, 1]]))
        assert [p.cell_row for p in players] == [5, 5, None]


class TestEarlyShot:
    CTX = _open_map(3, 3)

    def _pair(self, waited: int, **shooter) -> tuple[PlayerState, PlayerState]:
        """A shooter and an enemy Downed *waited* ticks before tick 100."""
        attacker = _ps(**{"game_awareness": 0, **shooter})
        return attacker, _ps("heavy", "blue", cell_col=1, last_downed_time=100 - waited)

    def _target(self, attacker, enemy, roll: float = 0.0, ctx_map=CTX):
        with patch("matches.sim_helpers.combat.random.random", return_value=roll) as r:
            target = _early_shot_target(attacker, [attacker, enemy], 100, ctx_map)
        return target, r.call_count

    @pytest.mark.parametrize(
        "waited, fires", [(5, False), (6, True), (7, True), (8, False)]
    )
    def test_only_just_before_the_enemy_is_taggable(
        self, waited: int, fires: bool
    ) -> None:
        assert NOT_TARGETABLE_TICKS == 8
        attacker, enemy = self._pair(waited)
        target, rolls = self._target(attacker, enemy)
        assert (target is enemy, rolls) == (fires, int(fires))

    @pytest.mark.parametrize(
        "awareness, roll, fires",
        [(0, 0.49, True), (0, 0.5, False), (50, 0.24, True), (50, 0.25, False)]
        + [(100, 0.0, False)],
    )
    def test_game_awareness_times_it(
        self, awareness: int, roll: float, fires: bool
    ) -> None:
        attacker, enemy = self._pair(7, game_awareness=awareness)
        assert (self._target(attacker, enemy, roll)[0] is enemy) == fires

    def test_needs_shots_sight_a_map_and_the_follow_rule(self) -> None:
        assert self._target(*self._pair(7, final_shots=0)) == (None, 0)
        assert self._target(*self._pair(7), ctx_map=None) == (None, 0)
        blind = _open_map(3, 3)
        blind.sight_data = {}
        assert self._target(*self._pair(7), ctx_map=blind) == (None, 0)
        with patch("matches.sim_helpers.combat.may_tag", return_value=False):
            assert self._target(*self._pair(7)) == (None, 0)
        attacker, enemy = self._pair(7)
        enemy.final_lives = 0
        assert self._target(attacker, enemy) == (None, 0)

    def test_the_switch_draws_nothing(self) -> None:
        with patch.object(engagement, "EARLY_SHOT_TICKS", 0):
            assert self._target(*self._pair(7)) == (None, 0)

    def test_a_tag_roll_plans_it_only_with_nobody_taggable(self) -> None:
        attacker, enemy = self._pair(7)
        up = _ps("scout", "blue", cell_col=2)

        def planned(players: list) -> list[str]:
            # The action draw, then ``choose_tag_target``'s when it has targets.
            draws = [["tag_player"], [up]]
            with (
                patch("random.choices", side_effect=draws),
                patch("random.random", return_value=0.0),
                patch("matches.sim_helpers.skill.hesitates", return_value=False),
            ):
                plans = plan_action(
                    attacker, players, 100, self.CTX, time_domain="ticks"
                )
            return [p["type"] for p in plans]

        assert planned([attacker, enemy]) == ["early_shot"]
        assert planned([attacker, enemy, up]) == ["tag"]

    def test_it_spends_a_shot_and_misses(self) -> None:
        attacker, enemy = self._pair(7)
        log = EventLog()
        assert resolve_early_shot(attacker, enemy, 100, _ctx(log))
        assert (attacker.final_shots, attacker.last_shot_time) == (19, 100)
        assert attacker.counters.shots_missed == 1
        assert (enemy.final_lives, enemy.counters.times_tagged) == (10, 0)
        [event] = log.entries
        assert event["event_type"] == "miss"
        assert event["metadata"]["early"] is True
        assert event["description"] == "red scout fires too early at blue heavy"

    def test_an_ammo_keeps_its_shots(self) -> None:
        attacker, enemy = self._pair(7, role="ammo")
        assert resolve_early_shot(attacker, enemy, 100, _ctx(EventLog()))
        assert attacker.final_shots == 20

    def test_a_shooter_downed_this_tick_does_not_fire(self) -> None:
        attacker, enemy = self._pair(7, last_downed_time=100)
        assert not resolve_early_shot(attacker, enemy, 100, _ctx(EventLog()))
        assert attacker.final_shots == 20


class TestPace:
    GOAL = (0, 7)

    def _runner(self, threats: int = 0, **kwargs) -> PlayerState:
        player = _ps(known_threats=threats, game_awareness=60, **kwargs)
        player._committed_goal = (self.GOAL, False, 9999)
        return player

    @pytest.mark.parametrize(
        "threats, roll, jogs",
        [(0, 0.59, False), (0, 0.6, True), (2, 0.59, True), (2, 0.6, False)],
    )
    def test_awareness_picks_the_pace(
        self, threats: int, roll: float, jogs: bool
    ) -> None:
        player = self._runner(threats)
        with patch("matches.sim_helpers.pace.random.random", return_value=roll):
            pace.choose_pace(player, self.GOAL, 0)
        assert player.is_jogging is jogs

    def test_one_roll_a_goal_and_a_gap_between_rolls(self) -> None:
        player = self._runner()
        with patch("matches.sim_helpers.pace.random.random", return_value=0.0) as r:
            for tick in range(10):
                pace.choose_pace(player, self.GOAL, tick)
            assert r.call_count == 1
            for tick in range(10, 14):  # a goal that changes every tick
                player._committed_goal = ((tick, 0), False, 9999)
                pace.choose_pace(player, (tick, 0), tick)
            assert r.call_count == 2

    def test_an_override_goal_is_a_sprint_with_no_roll(self) -> None:
        player = self._runner(is_jogging=True)
        player._committed_goal = None
        with patch("matches.sim_helpers.pace.random.random") as r:
            pace.choose_pace(player, self.GOAL, 0)
        assert (player.is_jogging, r.call_count) == (False, 0)

    def test_a_jogger_covers_sixty_percent(self) -> None:
        ctx_map = _open_map(1, 60)
        reached = []
        for jogging in (False, True):
            player = self._runner(speed=100)
            player._committed_goal = ((0, 59), False, 9999)
            player.is_jogging = jogging
            player._pace_goal = (0, 59)
            for tick in range(50):
                BatchSimulator()._advance_player(player, [player], tick, ctx_map, "")
            reached.append(player.cell_col)
        # 0.6 a tick: 30, less what the float carry still holds.
        assert reached[0] == 50 and reached[1] in (29, 30)

    def test_only_a_sprinter_misses_sightings(self) -> None:
        player = self._runner(_sprinted_at=4)
        with patch("matches.sim_helpers.pace.random.random", return_value=0.49) as r:
            assert pace.misses_sightings(player, 5)
            assert not pace.misses_sightings(player, 6)  # it stopped
            assert r.call_count == 1
            with patch.object(pace, "PACE", False):
                assert not pace.misses_sightings(player, 5)
        with patch("matches.sim_helpers.pace.random.random", return_value=0.5):
            assert not pace.misses_sightings(player, 5)
