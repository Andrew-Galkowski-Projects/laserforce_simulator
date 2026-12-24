"""IMPORT-05: an Imported round's Movement heatmap from its recorded positions (spec #636).

Through ``GET /api/rounds/<id>/heatmap/`` over ``TdfBuilder`` logs, on the
``test_playback_tracks`` Arena map: one pixel a centimetre, 50 pixels a Cell.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import User
from laserforce_simulator.testing import assert_owner_only
from matches.models import GameRound
from matches.playback_tracks import track_occupancy
from matches.tdf_import import import_tdf

from .tdf_fixtures import fps_game
from .test_playback_tracks import (
    ARENA,
    NO_ARENA,
    NO_POSITIONS,
    NOT_LOADED,
    at,
    import_with,
    load_map,
)
from .test_playback_tracks import TestOtherRounds as _OtherRounds

pytestmark = pytest.mark.django_db


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


def heatmap(user: User, game_round: GameRound) -> dict:
    api = APIClient()
    api.force_login(user)
    response = api.get(f"/api/rounds/{game_round.pk}/heatmap/")
    assert response.status_code == 200, response.content
    return response.json()["data"]


def commander_cells(user: User, game_round: GameRound) -> dict[str, int]:
    """The red Commander's (entity ``#R1``) occupancy."""
    pid = game_round.actual_game_log.entity_players["#R1"]
    return heatmap(user, game_round)["cell_occupancy_json"].get(str(pid), {})


class TestTrackOccupancy:
    def test_each_sample_is_one_tick_in_its_cell(self) -> None:
        tracks = {
            7: [[[0, 0, 0, 0], [1, 49, 49, 0], [2, 50, 49, 0]], [[9, 75, 120, 0]]],
            8: [],
        }
        assert track_occupancy(tracks, 50) == {"7": {"0,0": 2, "0,1": 1, "2,1": 1}}

    def test_an_off_grid_sample_keeps_its_cell(self) -> None:
        """Not clamped, as Playback does not clamp it; the canvas clips it."""
        tracks = {7: [[[0, -1, 5000, 0]]]}
        assert track_occupancy(tracks, 50) == {"7": {"100,-1": 1}}

    def test_no_tracks_no_cells(self) -> None:
        assert track_occupancy({}, 50) == {}


class TestImportedHeatmap:
    def test_the_logs_own_map_with_each_samples_cell(self, user: User) -> None:
        arena_map = load_map()
        game_round = import_tdf(fps_game().data(), user=user)
        data = heatmap(user, game_round)
        assert data["has_map"] is True
        assert data["map_notice"] is None
        assert data["arena_map"] == {"id": arena_map.pk, "name": "Greybox arena"}
        assert data["zone_size"] == 50
        pid = game_round.actual_game_log.entity_players["#R1"]
        # (2150, 1275) and (2200, 1275) pixels.
        assert data["cell_occupancy_json"] == {str(pid): {"25,43": 1, "25,44": 1}}

    def test_the_roster_is_every_player_of_the_round(self, user: User) -> None:
        load_map()
        game_round = import_tdf(fps_game().data(), user=user)
        roster = heatmap(user, game_round)["player_roster"]
        assert len(roster) == game_round.player_states.count()
        assert {e["team_color"] for e in roster} == {"red", "blue"}

    def test_a_gap_adds_nothing(self, user: User) -> None:
        load_map()
        game_round = import_with(user, ARENA, at(0, 0.0, 0.0), at(1000, 0.0, 0.0))
        # Ticks 0 and 10, nine missing between them: still two samples.
        assert commander_cells(user, game_round) == {"30,40": 2}

    def test_two_samples_in_one_tick_count_once(self, user: User) -> None:
        load_map()
        game_round = import_with(user, ARENA, at(0, 0.0, 0.0), at(50, 0.0, 0.0))
        assert commander_cells(user, game_round) == {"30,40": 1}

    def test_a_map_loaded_after_the_import_is_found(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        assert heatmap(user, game_round)["has_map"] is False
        load_map()
        assert heatmap(user, game_round)["has_map"] is True

    def test_only_the_owner_sees_it(self, user: User) -> None:
        load_map()
        game_round = import_tdf(fps_game().data(), user=user)
        other = get_user_model().objects.create_user(email="other@example.com")
        url = f"/api/rounds/{game_round.pk}/heatmap/"
        assert_owner_only(url, owner=user, other=other)


class TestImportedNotice:
    def assert_notice(self, data: dict, notice: str) -> None:
        assert data["map_notice"] == notice
        assert data["has_map"] is False
        assert data["arena_map"] is None
        assert data["cell_occupancy_json"] == {}

    def test_no_positions(self, user: User) -> None:
        load_map()
        self.assert_notice(heatmap(user, import_with(user, ARENA)), NO_POSITIONS)

    def test_no_arena(self, user: User) -> None:
        load_map()
        game_round = import_with(user, at(0, 0.0, 0.0))
        self.assert_notice(heatmap(user, game_round), NO_ARENA)

    def test_a_map_that_is_not_loaded(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        self.assert_notice(heatmap(user, game_round), NOT_LOADED)


class TestOtherRoundsHeatmap:
    """Simulated, or neither simulated nor imported: as before, no notice."""

    @pytest.mark.parametrize("simulated", [True, False])
    def test_its_own_map_and_no_notice(self, user: User, simulated: bool) -> None:
        game_round = _OtherRounds.round_with_a_commander(
            user, "Hm", simulated=simulated
        )
        data = heatmap(user, game_round)
        assert data["map_notice"] is None
        assert data["has_map"] is True
        assert data["arena_map"]["id"] == game_round.arena_map_id

    def test_no_map_and_no_notice(self, user: User) -> None:
        game_round = _OtherRounds.round_with_a_commander(user, "Hn", mapped=False)
        data = heatmap(user, game_round)
        assert (data["has_map"], data["map_notice"]) == (False, None)
