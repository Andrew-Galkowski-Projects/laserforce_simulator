"""Tests for the round-playback map overlay (``matches.playback``).

The overlay reconstructs each player's corridor-faithful route from the
persisted ``event_type="movement"`` ``GameEvent`` rows (MOVE-01 stores only the
Advance's start + end cell) using the simulator's own A* (``astar_path``), and
ships ``{"zone_size", "players": [...]}`` for the canvas overlay drawn on the
processed map PNG. Map-less rounds (3-zone fallback) yield ``None``. ANG-08
deleted the HTML events screen these tests also drove.
"""

from __future__ import annotations

from django.test import TestCase

from core.models import (
    ArenaMap,
    BaseSightLineConfig,
    MapBaseConfig,
    MapZoneConfig,
    SightLineConfig,
)
from matches.models import GameEvent, GameRound, PlayerRoundState
from matches.tests.conftest import make_team_with_slots
from matches.playback import build_playback_map


def _make_arena_map(name: str = "PbArena") -> tuple[ArenaMap, int]:
    """A minimal fully-configured ``ArenaMap`` (4x4 all-floor grid) so
    ``load_map_context`` resolves without raising. Mirrors the helper in
    ``test_heatmap.py`` / ``test_simulation_view_paths.py``.
    """
    zone_size = 50
    zone_data = [[1] * 4 for _ in range(4)]
    arena_map = ArenaMap.objects.create(
        name=name, img_width=4 * zone_size, img_height=4 * zone_size
    )
    MapZoneConfig.objects.create(
        arena_map=arena_map,
        zone_size=zone_size,
        zone_data=zone_data,
        confirmed=True,
    )
    MapBaseConfig.objects.create(
        arena_map=arena_map, base_type="red", x_px=zone_size // 2, y_px=zone_size // 2
    )
    MapBaseConfig.objects.create(
        arena_map=arena_map,
        base_type="blue",
        x_px=4 * zone_size - zone_size // 2,
        y_px=4 * zone_size - zone_size // 2,
    )
    SightLineConfig.objects.create(
        arena_map=arena_map, zone_size=zone_size, sight_data={}
    )
    BaseSightLineConfig.objects.create(
        arena_map=arena_map, base_type="red", zone_size=zone_size, visible_cells=[]
    )
    BaseSightLineConfig.objects.create(
        arena_map=arena_map, base_type="blue", zone_size=zone_size, visible_cells=[]
    )
    return arena_map, zone_size


def _round(arena_map, zone_size, *, prefix: str):
    red, red_players = make_team_with_slots(prefix + "R")
    blue, blue_players = make_team_with_slots(prefix + "B")
    gr = GameRound.objects.create(
        round_number=1,
        team_red=red,
        team_blue=blue,
        arena_map=arena_map,
        zone_size=zone_size,
    )
    return gr, red_players, blue_players


def _move(gr, actor, ts, start, end, route=None):
    metadata = {
        "actor_role": "commander",
        "start_row": start[0],
        "start_col": start[1],
        "end_row": end[0],
        "end_col": end[1],
        "cell_row": end[0],
        "cell_col": end[1],
        "new_zone": 1,
    }
    if route is not None:
        metadata["route"] = route
    GameEvent.objects.create(
        game_round=gr,
        timestamp=ts,
        event_type="movement",
        actor=actor,
        points_awarded=0,
        description=f"{actor.name} moves to cell ({end[0]}, {end[1]})",
        metadata=metadata,
    )


class TestBuildPlaybackMap(TestCase):
    def test_returns_none_without_map(self) -> None:
        gr, _r, _b = _round(None, None, prefix="PbNoMap")
        self.assertIsNone(build_playback_map(gr))

    def test_the_opening_event_gives_the_spawn(self) -> None:
        """MECH-15: the logged spawn Cell wins over the first move's start."""
        arena_map, zone_size = _make_arena_map("PbStart")
        gr, red_players, _b = _round(arena_map, zone_size, prefix="PbStart")
        for role, cell in (("commander", (0, 1)), ("medic", (2, 2))):
            PlayerRoundState.objects.create(
                game_round=gr,
                player=red_players[role],
                team_color="red",
                role=role,
                cell_row=3,
                cell_col=3,
                starting_lives=15,
                starting_shots=30,
            )
            GameEvent.objects.create(
                game_round=gr,
                timestamp=0,
                event_type="game_start",
                actor=red_players[role],
                metadata={"cell_row": cell[0], "cell_col": cell[1]},
            )
        _move(gr, red_players["commander"], 5, (0, 2), (0, 3))
        result = build_playback_map(gr)
        assert result is not None
        spawns = {p["role"]: (p["spawn"], len(p["moves"])) for p in result["players"]}
        self.assertEqual(spawns, {"commander": ([0, 1], 1), "medic": ([2, 2], 0)})

    def test_reconstructs_corridor_faithful_routes(self) -> None:
        arena_map, zone_size = _make_arena_map("PbRoutes")
        gr, red_players, _b = _round(arena_map, zone_size, prefix="PbRoutes")
        commander = red_players["commander"]
        PlayerRoundState.objects.create(
            game_round=gr,
            player=commander,
            team_color="red",
            role="commander",
            cell_row=0,
            cell_col=0,
        )
        # Two Advances along the top row: (0,0)->(0,2)->(2,2).
        _move(gr, commander, 4, (0, 0), (0, 2))
        _move(gr, commander, 10, (0, 2), (2, 2))

        payload = build_playback_map(gr)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["zone_size"], zone_size)

        players = {p["id"]: p for p in payload["players"]}
        p = players[commander.id]
        self.assertEqual(p["team"], "red")
        self.assertEqual(p["role"], "commander")
        self.assertEqual(p["spawn"], [0, 0])

        # moves: [[ts, polyline], ...]; polyline excludes the start cell and
        # ends at the end cell, following the 4-connected grid corridor.
        self.assertEqual(len(p["moves"]), 2)
        ts0, poly0 = p["moves"][0]
        self.assertEqual(ts0, 4)
        self.assertEqual(poly0[-1], [0, 2])
        self.assertNotIn([0, 0], poly0)  # start excluded
        ts1, poly1 = p["moves"][1]
        self.assertEqual(ts1, 10)
        self.assertEqual(poly1[-1], [2, 2])


class TestPlaybackMapOrder(TestCase):
    """The map payload's order is pinned, not left to the database: players in
    ``PlayerRoundState.id`` order, each player's moves by (tick, event id)."""

    def _setup(self, prefix: str):
        arena_map, zone_size = _make_arena_map(prefix)
        gr, red_players, blue_players = _round(arena_map, zone_size, prefix=prefix)
        return gr, red_players, blue_players

    def test_players_in_state_id_and_moves_in_tick_then_id_order(self) -> None:
        gr, red_players, blue_players = self._setup("PbOrder")
        commander = red_players["commander"]
        heavy = blue_players["heavy"]
        for player, team, role in (
            (heavy, "blue", "heavy"),
            (commander, "red", "commander"),
        ):
            PlayerRoundState.objects.create(
                game_round=gr,
                player=player,
                team_color=team,
                role=role,
                cell_row=0,
                cell_col=0,
            )
        # Two Advances in the same tick: the earlier event (lower id) first.
        _move(gr, commander, 6, (0, 0), (0, 1), route=[[0, 1]])
        _move(gr, commander, 6, (0, 1), (1, 1), route=[[1, 1]])
        _move(gr, commander, 2, (0, 0), (0, 0), route=[[0, 0]])

        payload = build_playback_map(gr)

        state_ids = list(
            PlayerRoundState.objects.filter(game_round=gr)
            .order_by("id")
            .values_list("player_id", flat=True)
        )
        self.assertEqual([p["id"] for p in payload["players"]], state_ids)
        moves = {p["id"]: p for p in payload["players"]}[commander.id]["moves"]
        self.assertEqual(moves, [[2, [[0, 0]]], [6, [[0, 1]]], [6, [[1, 1]]]])

    def test_queries_pin_their_order(self) -> None:
        """SQL-level guard: without an explicit ORDER BY the order above is
        whatever the backend happens to return (Postgres does not promise
        insertion order)."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        gr, red_players, _b = self._setup("PbOrderSql")
        PlayerRoundState.objects.create(
            game_round=gr,
            player=red_players["commander"],
            team_color="red",
            role="commander",
            cell_row=0,
            cell_col=0,
        )
        with CaptureQueriesContext(connection) as ctx:
            build_playback_map(gr)
        sqls = [q["sql"] for q in ctx.captured_queries]
        states_sql = next(s for s in sqls if "playerroundstate" in s.lower())
        events_sql = next(s for s in sqls if "gameevent" in s.lower())
        self.assertRegex(states_sql, r'ORDER BY\s+"matches_playerroundstate"\."id"')
        self.assertRegex(
            events_sql,
            r'ORDER BY\s+"matches_gameevent"\."timestamp" ASC,\s*'
            r'"matches_gameevent"\."id"',
        )


class TestPlaybackMapRoleLimits(TestCase):
    """RV-07a (spec #575): every map player carries its role's limits, so the
    SPA keeps no copy of the role table."""

    LIMIT_KEYS = ("max_lives", "max_shots", "special_cost", "max_missiles")

    def _player(self, role: str, *, stored_role: str | None = None, **state) -> dict:
        arena_map, zone_size = _make_arena_map(f"PbLimits{role}{stored_role}")
        gr, red_players, _b = _round(
            arena_map, zone_size, prefix=f"PbLim{role}{stored_role}"
        )
        player = red_players[role]
        PlayerRoundState.objects.create(
            game_round=gr,
            player=player,
            team_color="red",
            role=stored_role or role,
            cell_row=0,
            cell_col=0,
            **state,
        )
        payload = build_playback_map(gr)
        assert payload is not None
        return {p["id"]: p for p in payload["players"]}[player.id]

    def _limits(self, p: dict) -> tuple:
        return tuple(p[key] for key in self.LIMIT_KEYS)

    def test_every_player_carries_the_limit_keys_after_role(self) -> None:
        arena_map, zone_size = _make_arena_map("PbLimitKeys")
        gr, red_players, blue_players = _round(
            arena_map, zone_size, prefix="PbLimitKeys"
        )
        for player, team, role in (
            (red_players["commander"], "red", "commander"),
            (blue_players["heavy"], "blue", "heavy"),
            (blue_players["medic"], "blue", "medic"),
        ):
            PlayerRoundState.objects.create(
                game_round=gr,
                player=player,
                team_color=team,
                role=role,
                cell_row=0,
                cell_col=0,
            )
        payload = build_playback_map(gr)
        assert payload is not None
        players = payload["players"]
        self.assertEqual(len(players), 3)
        for p in players:
            keys = list(p)
            at = keys.index("role")
            self.assertEqual(tuple(keys[at + 1 : at + 5]), self.LIMIT_KEYS)

    def test_commander_limits(self) -> None:
        p = self._player("commander", starting_missiles=5)
        self.assertEqual(self._limits(p), (30, 60, 20, 5))

    def test_heavy_limits_have_no_special_cost(self) -> None:
        p = self._player("heavy", starting_missiles=5)
        self.assertEqual(self._limits(p), (20, 40, None, 5))

    def test_scout_limits(self) -> None:
        self.assertEqual(self._limits(self._player("scout")), (30, 60, 10, 0))

    def test_medic_limits(self) -> None:
        self.assertEqual(self._limits(self._player("medic")), (20, 30, 10, 0))

    def test_ammo_limits(self) -> None:
        self.assertEqual(self._limits(self._player("ammo")), (20, 15, 15, 0))

    def test_role_is_case_insensitive(self) -> None:
        p = self._player("commander", stored_role="Commander", starting_missiles=5)
        self.assertEqual(self._limits(p), (30, 60, 20, 5))

    def test_max_missiles_follows_stored_starting_missiles(self) -> None:
        p = self._player("commander", starting_missiles=3)
        self.assertEqual(p["max_missiles"], 3)


class TestStoredRoutePreferred(TestCase):
    def test_uses_stored_route_verbatim_over_astar(self) -> None:
        """When a movement event carries ``metadata["route"]`` (the true cells
        the sim walked), the overlay uses it verbatim rather than re-deriving
        a path with A* — even a winding route that A* would never produce."""
        arena_map, zone_size = _make_arena_map("PbStored")
        gr, red_players, _b = _round(arena_map, zone_size, prefix="PbStored")
        commander = red_players["commander"]
        PlayerRoundState.objects.create(
            game_round=gr,
            player=commander,
            team_color="red",
            role="commander",
            cell_row=0,
            cell_col=0,
        )
        winding = [[1, 0], [1, 1], [0, 1], [0, 2], [0, 3]]
        _move(gr, commander, 4, (0, 0), (0, 3), route=winding)

        payload = build_playback_map(gr)
        p = {pl["id"]: pl for pl in payload["players"]}[commander.id]
        self.assertEqual(p["moves"], [[4, winding]])


class TestSimulationPersistsRoute(TestCase):
    def test_movement_events_carry_route_metadata(self) -> None:
        """An end-to-end map round persists ``metadata["route"]`` on its
        movement events: the exact cells walked, ending at the end cell —
        wired PlayerState.movement_routes -> _move_player_in_memory -> flush."""
        import random
        from unittest.mock import patch

        from core.map_processing import compute_sight_lines
        from core.models import SightLineConfig
        from matches.models import GameEvent as GE
        from matches.simulation import BatchSimulator

        arena_map, zone_size = _make_arena_map("PbSim")
        # Real sight lines so role positioning + movement actually fire.
        SightLineConfig.objects.filter(arena_map=arena_map).update(
            sight_data=compute_sight_lines([[1] * 4 for _ in range(4)])
        )
        red, _r = make_team_with_slots("PbSimR")
        blue, _b = make_team_with_slots("PbSimB")

        random.seed(42)
        # GEN-01: movement events (and their route metadata) are a ``full``-tier
        # write — request ``full`` (default ``scores`` persists no movement).
        with patch.object(BatchSimulator, "ROUND_TICKS", 120):
            gr = BatchSimulator().simulate_single_round_detailed(
                red, blue, arena_map=arena_map, fidelity="full"
            )

        moves = list(GE.objects.filter(game_round=gr, event_type="movement"))
        self.assertTrue(moves, "expected movement events on a map round")
        routed = [m for m in moves if m.metadata.get("route")]
        self.assertTrue(routed, "expected at least one movement event with a route")
        for m in routed:
            route = m.metadata["route"]
            self.assertIsInstance(route, list)
            self.assertEqual(route[-1], [m.metadata["end_row"], m.metadata["end_col"]])


class TestHeadings(TestCase):
    """MECH-27: where each player looked goes from the simulator to the map payload."""

    def _simulate(self, prefix: str, fidelity: str) -> GameRound:
        from unittest.mock import patch

        from core.map_processing import compute_sight_lines
        from matches.simulation import BatchSimulator

        arena_map, _ = _make_arena_map(prefix)
        SightLineConfig.objects.filter(arena_map=arena_map).update(
            sight_data=compute_sight_lines([[1] * 4 for _ in range(4)])
        )
        red, _r = make_team_with_slots(prefix + "R")
        blue, _b = make_team_with_slots(prefix + "B")
        with patch.object(BatchSimulator, "ROUND_TICKS", 120):
            return BatchSimulator().simulate_single_round_detailed(
                red, blue, arena_map=arena_map, fidelity=fidelity, rng_seed=42
            )

    def test_a_full_round_ships_every_players_turns(self) -> None:
        gr = self._simulate("PbHead", "full")
        payload = build_playback_map(gr)
        assert payload is not None
        self.assertEqual(payload["cone_degrees"], 110)
        self.assertEqual(len(payload["players"]), 12)
        for player in payload["players"]:
            ticks = [tick for tick, _degrees in player["headings"]]
            self.assertEqual(ticks, sorted(set(ticks)))
            for _tick, degrees in player["headings"]:
                self.assertIn(degrees, range(360))

    def test_a_scores_round_keeps_none(self) -> None:
        self.assertIsNone(self._simulate("PbHeadLow", "scores").headings_json)

    def test_a_round_from_before_headings_ships_none(self) -> None:
        gr = self._simulate("PbHeadOld", "full")
        gr.headings_json = None
        payload = build_playback_map(gr)
        assert payload is not None
        self.assertTrue(payload["players"])
        self.assertNotIn("headings", payload["players"][0])
