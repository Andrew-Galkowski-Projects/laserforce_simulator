"""IMPORT-03: an Imported round's Position tracks on the Playback map (spec #633).

Everything goes through ``GET /api/rounds/<id>/playback/``, over logs built by
``TdfBuilder`` and an Arena map with a World grid of one pixel per centimetre.
"""

from __future__ import annotations

import math
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ArenaMap
from laserforce_simulator.testing import assert_owner_only
from matches.models import ActualGameLog, GameRound, PlayerRoundState
from matches.playback_tracks import position_runs
from matches.tdf_import import import_tdf
from matches.tdf_parser import TdfPosition
from teams.models import Player

from .tdf_fixtures import TdfBuilder, fps_game
from .test_playback_map import _make_arena_map, _round

pytestmark = pytest.mark.django_db

NO_POSITIONS = "No map: this game log has no player positions."
NO_ARENA = "No map: this game log does not name its map."
NOT_LOADED = 'No map: "Greybox" (greybox) is not loaded in this app.'
ARENA = (101, "greybox", "Greybox", -20.0, -15.0, 40.0, 30.0)


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


def load_map(key: str = "greybox") -> ArenaMap:
    """An Arena map whose image pixel is one centimetre from (-20 m, -15 m)."""
    return ArenaMap.objects.create(
        name="Greybox arena",
        map_key=key,
        world_grid={
            "x0": -20.0,
            "z0": -15.0,
            "cell_m": 0.5,
            "cell_px": 50,
            "cols": 80,
            "rows": 60,
        },
    )


def at(ms: int, x: object, z: object, yaw: object = 0.0, who: str = "#R1") -> tuple:
    """A ``100`` record on the floor."""
    return (100, ms, who, x, 0.0, z, yaw)


def _sample(ms: int, x: float = 0.0, who: str = "#R1") -> TdfPosition:
    """A parsed position, for numbers the parser would refuse."""
    return TdfPosition(ms=ms, entity=who, x=x, y=0.0, z=0.0, yaw=0.0)


def import_with(user: User, *records: tuple) -> GameRound:
    game = fps_game()
    game.tail = list(records)
    return import_tdf(game.data(), user=user)


def playback(user: User, game_round: GameRound) -> dict:
    api = APIClient()
    api.force_login(user)
    response = api.get(f"/api/rounds/{game_round.pk}/playback/")
    assert response.status_code == 200, response.content
    return response.json()["data"]


def tracks(user: User, *records: tuple) -> dict[str, list]:
    """Each drawn player's track by name, for a log with ``records``."""
    game_round = import_with(user, ARENA, *records)
    return {p["name"]: p["track"] for p in playback(user, game_round)["map"]["players"]}


class TestMap:
    def test_a_track_player_on_the_logs_own_map(self, user: User) -> None:
        arena_map = load_map()
        game_round = import_tdf(fps_game().data(), user=user)
        data = playback(user, game_round)
        assert data["map_notice"] is None
        untracked = data["map"].pop("untracked")
        assert len(untracked) == 9
        assert data["map"] == {
            "zone_size": 50,
            "arena_map": {"id": arena_map.pk, "name": "Greybox arena"},
            "players": [
                {
                    "id": game_round.actual_game_log.entity_players["#R1"],
                    "name": "Commander R",
                    "team": "red",
                    "role": "commander",
                    "max_lives": 30,
                    "max_shots": 60,
                    "special_cost": 20,
                    "max_missiles": 5,
                    "scout": 0,
                    # (1.5, -2.25) and (2.0, -2.25) metres.
                    "track": [[[0, 2150, 1275, 90], [1, 2200, 1275, 95]]],
                }
            ],
        }

    def test_a_map_loaded_after_the_import_appears(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        load_map("another")
        data = playback(user, game_round)
        assert (data["map"], data["map_notice"]) == (None, NOT_LOADED)
        load_map()
        data = playback(user, game_round)
        assert len(data["map"]["players"]) == 1
        assert data["map_notice"] is None

    def test_the_side_is_the_rounds_and_the_match_is_by_entity(
        self, user: User
    ) -> None:
        """The second game puts the first game's red Commander on the blue Side,
        renamed since."""
        load_map()
        import_tdf(fps_game().data(), user=user)
        commander = Player.objects.get(name="Commander R")
        second = fps_game()
        second.start = "20260406193000"
        second.players = [
            (pid, {"Commander R": "X", "Commander B": "Commander R"}.get(n, n), t, c)
            for pid, n, t, c in second.players
        ]
        second.tail = [ARENA, at(0, 0, 0, who="#B1")]
        game_round = import_tdf(second.data(), user=user)
        Player.objects.filter(pk=commander.pk).update(name="Renamed")
        (player,) = playback(user, game_round)["map"]["players"]
        assert (player["id"], player["team"]) == (commander.pk, "blue")
        assert commander.team == game_round.team_red

    def test_only_the_owner_sees_it(self, user: User) -> None:
        load_map()
        game_round = import_tdf(fps_game().data(), user=user)
        other = get_user_model().objects.create_user(email="other@example.com")
        url = f"/api/rounds/{game_round.pk}/playback/"
        assert_owner_only(url, owner=user, other=other)


class TestNotice:
    """Why there is no map; the first reason that holds is given."""

    def test_no_positions_comes_before_everything(self, user: User) -> None:
        data = playback(user, import_with(user))
        assert (data["map"], data["map_notice"]) == (None, NO_POSITIONS)

    def test_no_positions_on_a_loaded_map(self, user: User) -> None:
        load_map()
        data = playback(user, import_with(user, ARENA))
        assert (data["map"], data["map_notice"]) == (None, NO_POSITIONS)

    def test_positions_without_an_arena(self, user: User) -> None:
        load_map()
        data = playback(user, import_with(user, at(0, 0, 0)))
        assert (data["map"], data["map_notice"]) == (None, NO_ARENA)

    def test_a_map_that_is_not_loaded(self, user: User) -> None:
        data = playback(user, import_with(user, ARENA, at(0, 0, 0)))
        assert (data["map"], data["map_notice"]) == (None, NOT_LOADED)

    def test_a_map_without_its_world_grid_counts_as_not_loaded(
        self, user: User
    ) -> None:
        arena_map = load_map()
        arena_map.world_grid = None
        arena_map.save()
        data = playback(user, import_with(user, ARENA, at(0, 0, 0)))
        assert (data["map"], data["map_notice"]) == (None, NOT_LOADED)


class TestTrack:
    """One ``[tick, x_px, y_px, yaw]`` a sample, in runs; 100 px is a metre and
    the world's origin is at (2000, 1500)."""

    @pytest.fixture(autouse=True)
    def _map(self) -> None:
        load_map()

    def test_every_player_with_samples_has_a_track(self, user: User) -> None:
        drawn = tracks(user, at(0, 0, 0, who="#B3"), at(0, 1, 1), at(0, 2, 2, who="@R"))
        assert drawn == {
            "Commander R": [[[0, 2100, 1600, 0]]],
            "Scout B": [[[0, 2000, 1500, 0]]],
        }

    def test_a_missing_tick_starts_a_new_run(self, user: User) -> None:
        samples = [at(0, 0, 0), at(500, 0, 0), at(1500, 0, 0), at(2000, 0, 0)]
        (track,) = tracks(user, *samples).values()
        assert [[s[0] for s in run] for run in track] == [[0, 1], [3, 4]]

    def test_a_move_over_ten_metres_starts_a_new_run(self, user: User) -> None:
        samples = [at(0, 0, 0), at(500, 6, 8), at(1000, -0.01, 0), at(1500, 0, 0)]
        (track,) = tracks(user, *samples).values()
        # 6 and 8 metres are exactly 10 apart, which is still one run.
        assert [[s[0] for s in run] for run in track] == [[0, 1], [2, 3]]

    def test_samples_are_put_in_order_and_one_is_kept_a_tick(self, user: User) -> None:
        samples = [at(1000, 3, 0), at(0, 1, 0), at(500, 2, 0), at(999, 9, 0)]
        (track,) = tracks(user, *samples).values()
        assert [s[:2] for run in track for s in run] == [
            [0, 2100],
            [1, 2200],
            [2, 2300],
        ]

    def test_a_point_off_the_grid_is_not_clamped(self, user: User) -> None:
        (track,) = tracks(user, at(0, -21, 16, -179.6)).values()
        assert track == [[[0, -100, 3100, -180]]]

    # The parser refuses these numbers since IMPORT-04 (test_tdf_parser.py), so
    # they reach Playback only from a log kept before that: built directly here.
    @pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "1e308"])
    @pytest.mark.parametrize("field", ["x", "z", "yaw"])
    def test_a_number_that_cannot_be_placed_drops_its_sample(
        self, bad: str, field: str
    ) -> None:
        value = {"x": 0.0, "z": 0.0, "yaw": 0.0, field: float(bad)}
        broken = TdfPosition(500, "#R1", value["x"], 0.0, value["z"], value["yaw"])
        runs = position_runs([_sample(0), broken, _sample(1000)])
        assert [[s.ms for s in run] for run in runs["#R1"]] == [[0], [1000]]

    def test_a_player_whose_every_sample_is_dropped_has_no_track(self) -> None:
        runs = position_runs([_sample(0, x=math.nan), _sample(0, who="#B1")])
        assert list(runs) == ["#B1"]


class TestUntracked:
    """IMPORT-10: ``map.untracked`` lists the players the map draws no marker for."""

    @pytest.fixture(autouse=True)
    def _map(self) -> None:
        load_map()

    @staticmethod
    def untracked(user: User, *records: tuple) -> list[str]:
        """The entities of a log with ``records`` that ``map.untracked`` names."""
        game_round = import_with(user, ARENA, *records)
        by_player = {
            pid: entity
            for entity, pid in game_round.actual_game_log.entity_players.items()
        }
        return [
            by_player[pid] for pid in playback(user, game_round)["map"]["untracked"]
        ]

    def test_players_with_no_positions_are_listed_in_map_order(
        self, user: User
    ) -> None:
        listed = self.untracked(user, at(0, 0, 0), at(0, 1, 1, who="#B3"))
        assert listed == ["#R2", "#R3", "#R4", "#R5", "#B1", "#B2", "#B4", "#B5"]

    def test_none_when_every_player_has_positions(self, user: User) -> None:
        players = [pid for pid, *_ in fps_game().players]
        assert self.untracked(user, *(at(0, 0, 0, who=pid) for pid in players)) == []

    def test_a_player_whose_every_position_is_dropped_is_listed(
        self, user: User
    ) -> None:
        records = [at(0, 0, 0, who=pid) for pid, *_ in fps_game().players]
        with_nan = [r for r in records if r[2] != "#B5"]
        log = import_with(user, ARENA, *with_nan)
        # The parser refuses NaN since IMPORT-04: put the dropped sample in the
        # kept log's parse instead.
        game = log.actual_game_log.read_game()
        game.positions.append(_sample(0, x=math.nan, who="#B5"))
        with patch.object(ActualGameLog, "read_game", return_value=game):
            data = playback(user, log)
        by_player = {p: e for e, p in log.actual_game_log.entity_players.items()}
        assert [by_player[p] for p in data["map"]["untracked"]] == ["#B5"]


class TestOtherRounds:
    """Simulated, or neither simulated nor imported: a route, no new key."""

    @staticmethod
    def round_with_a_commander(
        user: User, prefix: str, *, mapped: bool = True, simulated: bool = True
    ) -> GameRound:
        arena_map, zone_size = _make_arena_map(prefix) if mapped else (None, None)
        game_round, red, _ = _round(arena_map, zone_size, prefix=prefix)
        game_round.manager = user
        game_round.is_simulated = simulated
        game_round.save()
        PlayerRoundState.objects.create(
            game_round=game_round,
            player=red["commander"],
            team_color="red",
            role="commander",
            cell_row=2,
            cell_col=1,
        )
        return game_round

    @pytest.mark.parametrize("simulated", [True, False])
    def test_a_round_with_no_log_has_routes_and_no_new_keys(
        self, user: User, simulated: bool
    ) -> None:
        game_round = self.round_with_a_commander(user, "PtOn", simulated=simulated)
        data = playback(user, game_round)
        assert "map_notice" not in data
        assert "untracked" not in data["map"]
        [player] = data["map"]["players"]
        assert (player["spawn"], player["moves"]) == ([2, 1], [])
        assert "track" not in player

    def test_a_simulated_round_without_a_map_has_no_new_keys(self, user: User) -> None:
        data = playback(user, self.round_with_a_commander(user, "PtOff", mapped=False))
        assert data["map"] is None
        assert "map_notice" not in data

    def test_the_log_is_looked_for_once_and_never_for_a_simulated_round(
        self, user: User
    ) -> None:
        def log_queries(prefix: str, simulated: bool) -> int:
            game_round = self.round_with_a_commander(user, prefix, simulated=simulated)
            with CaptureQueriesContext(connection) as captured:
                playback(user, game_round)
            table = ActualGameLog._meta.db_table
            return sum(table in q["sql"] for q in captured)

        assert log_queries("PtSim", True) == 0
        assert log_queries("PtNoLog", False) == 1

    def test_the_query_count_does_not_grow(self, user: User) -> None:
        load_map()

        def queries(game: TdfBuilder) -> int:
            game_round = import_tdf(game.data(), user=user)
            with CaptureQueriesContext(connection) as captured:
                playback(user, game_round)
            return len(captured)

        small, big = fps_game(), fps_game()
        big.tail = [ARENA] + [
            at(ms, 0, 0, who=pid)
            for pid, *_ in big.players
            for ms in range(0, 30_000, 500)
        ]
        assert queries(small) == queries(big)
