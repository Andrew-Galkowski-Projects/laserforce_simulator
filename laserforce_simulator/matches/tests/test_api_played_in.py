"""The ``played_in`` ref on Match and Round detail: which League or Tournament
a Match belongs to, so its pages can link back there."""

from __future__ import annotations

from datetime import date

from django.test import TestCase
from rest_framework.test import APIClient

from conftest import get_shared_manager
from matches.models import (
    BracketNode,
    GameRound,
    League,
    Match,
    Season,
    SeasonPhase,
    SeriesMatch,
    Tournament,
)
from matches.tests.conftest import make_team_with_slots


class TestPlayedIn(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = get_shared_manager()
        self.api = APIClient()
        self.api.force_login(self.user)
        self.red, _ = make_team_with_slots("PlayedInRed")
        self.blue, _ = make_team_with_slots("PlayedInBlue")

    def make_match(self, season: Season | None = None) -> Match:
        return Match.objects.create(
            team_red=self.red, team_blue=self.blue, manager=self.user, season=season
        )

    def make_round(self, match: Match | None) -> GameRound:
        return GameRound.objects.create(
            match=match,
            round_number=1,
            team_red=self.red,
            team_blue=self.blue,
            manager=self.user,
        )

    def make_season(self) -> Season:
        league = League.objects.create(name="Back League", manager=self.user)
        return Season.objects.create(
            league=league, name="S1", start_date=date(2026, 1, 1)
        )

    def bracket_match(self, tournament: Tournament) -> Match:
        node = BracketNode.objects.create(
            tournament=tournament,
            bracket_round=1,
            position=0,
            team_a=self.red,
            team_b=self.blue,
        )
        match = self.make_match()
        SeriesMatch.objects.create(node=node, match=match, game_number=1)
        return match

    def assert_played_in(self, match: Match, expected: dict | None) -> None:
        """Both the Match and its Round name the same source."""
        game_round = self.make_round(match)
        for url in (f"/api/matches/{match.pk}/", f"/api/rounds/{game_round.pk}/"):
            data = self.api.get(url).json()["data"]
            self.assertEqual(data["played_in"], expected, url)

    def test_a_league_match_names_its_league(self) -> None:
        season = self.make_season()
        self.assert_played_in(
            self.make_match(season),
            {"kind": "league", "id": season.league_id, "name": "Back League"},
        )

    def test_a_tournament_match_names_its_tournament(self) -> None:
        cup = Tournament.objects.create(name="Back Cup", manager=self.user)
        self.assert_played_in(
            self.bracket_match(cup),
            {"kind": "tournament", "id": cup.pk, "name": "Back Cup"},
        )

    def test_a_league_playoff_match_names_the_league(self) -> None:
        season = self.make_season()
        playoffs = Tournament.objects.create(name="Playoffs", manager=self.user)
        SeasonPhase.objects.create(
            season=season, ordinal=2, phase_type="tournament", tournament=playoffs
        )
        self.assert_played_in(
            self.bracket_match(playoffs),
            {"kind": "league", "id": season.league_id, "name": "Back League"},
        )

    def test_a_match_on_its_own_is_null(self) -> None:
        self.assert_played_in(self.make_match(), None)

    def test_a_single_round_is_null(self) -> None:
        game_round = self.make_round(None)
        data = self.api.get(f"/api/rounds/{game_round.pk}/").json()["data"]
        self.assertIsNone(data["played_in"])
