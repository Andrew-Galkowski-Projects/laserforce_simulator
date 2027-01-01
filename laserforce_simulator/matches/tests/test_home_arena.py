"""CAL-18: a player in their own arena knows it better."""

from __future__ import annotations

import importlib
import json
import random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.test import SimpleTestCase, TestCase

from core.models import ArenaMap
from core.services import _DEFAULT_MAP_SITES, _DEFAULT_MAPS
from matches import lfstats_calibration as cal
from matches.live_bundle import new_game_payload
from matches.management.commands.lfstats_calibrate import (
    DEFAULT_MAP_FIXTURE,
    DEFAULT_TEST,
    DEFAULT_TRAIN,
)
from matches.sim_helpers.home_arena import HOME_BONUS, HOME_STATS, is_home
from matches.sim_helpers.map_loader import load_map_context
from matches.simulation import BatchSimulator
from matches.simulation.entrypoints import _SIMULATION_STATS, _PlayerData
from teams.models import Player, Team


def _players(home_site: str, site: str | None, stat: int = 50) -> list:
    roster = [
        (role, _PlayerData(i, f"P{i}", dict.fromkeys(_SIMULATION_STATS, stat), home))
        for i, (role, home) in enumerate(
            [("commander", home_site), ("medic", "Elsewhere")], start=1
        )
    ]
    return BatchSimulator()._make_players(roster, "red", site=site or "")


class IsHomeTest(SimpleTestCase):
    def test_same_site_whatever_the_case(self) -> None:
        self.assertTrue(is_home("Syracuse", " syracuse "))
        self.assertFalse(is_home("Syracuse", "Loveland"))

    def test_generated_and_lfstats_names_for_one_site(self) -> None:
        for generated, lfstats in (
            ("New York", "Syracuse"),
            ("San Marcos", "Invasion"),
            ("Saint George", "St George"),
            ("Auckland", "Auckland Wairau"),
        ):
            self.assertTrue(is_home(generated, lfstats), generated)

    def test_a_blank_is_nobodys_home(self) -> None:
        self.assertFalse(is_home("", ""))
        self.assertFalse(is_home("Syracuse", ""))


class HomeBonusTest(SimpleTestCase):
    def test_only_the_home_player_gets_it_and_only_on_the_home_stats(self) -> None:
        home, visitor = _players("Syracuse", "Syracuse")
        for stat in _SIMULATION_STATS:
            expected = 50 + (HOME_BONUS if stat in HOME_STATS else 0)
            self.assertEqual(getattr(home, stat), expected, stat)
            self.assertEqual(getattr(visitor, stat), 50, stat)

    def test_nobody_gets_it_in_an_arena_without_a_site(self) -> None:
        for player in _players("Syracuse", None):
            self.assertEqual({getattr(player, s) for s in HOME_STATS}, {50})

    def test_a_stat_stops_at_100(self) -> None:
        self.assertEqual(_players("Syracuse", "Syracuse", 99)[0].positioning, 100)


class HomeRoundTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.arena = cal.load_map_fixture(DEFAULT_MAP_FIXTURE)
        teams = []
        for name, site in (("Locals", "Syracuse"), ("Visitors", "Loveland")):
            team = Team.objects.create(name=name)
            roles = ["commander", "heavy", "scout_1", "scout_2", "medic", "ammo"]
            for role in roles:
                player = Player.objects.create(
                    team=team, name=f"{name} {role}", home_site=site
                )
                setattr(team, f"slot_{role}", player)
            team.save()
            teams.append(team)
        cls.locals, cls.visitors = teams

    def test_the_syracuse_fixture_has_its_site(self) -> None:
        self.assertEqual(self.arena.site, "Syracuse")
        ctx = load_map_context(self.arena)[0]
        assert ctx is not None
        self.assertEqual(ctx.site, "Syracuse")

    def test_a_saved_round_replays_without_a_second_bonus(self) -> None:
        with patch.object(BatchSimulator, "ROUND_TICKS", 60):
            game = BatchSimulator().simulate_single_round_detailed(
                self.locals, self.visitors, arena_map=self.arena, fidelity="scores"
            )
            home = game.roster_snapshot_json["red"][0]["stats"]
            away = game.roster_snapshot_json["blue"][0]["stats"]
            self.assertEqual(home["positioning"], 50 + HOME_BONUS)
            self.assertEqual(away["positioning"], 50)
            before = (game.red_points, game.blue_points)
            BatchSimulator().ensure_fidelity(game, "full")
            game.refresh_from_db()
            self.assertEqual((game.red_points, game.blue_points), before)
            self.assertEqual(
                game.roster_snapshot_json["red"][0]["stats"]["positioning"],
                50 + HOME_BONUS,
            )

    def test_a_live_game_gives_it_too(self) -> None:
        payload = new_game_payload(self.locals, self.visitors, self.arena)
        self.assertEqual(payload["red"][0]["stats"]["positioning"], 50 + HOME_BONUS)
        self.assertEqual(payload["blue"][0]["stats"]["positioning"], 50)

    def test_serial_equals_parallel(self) -> None:
        """A whole Round: a patched ROUND_TICKS does not reach a worker on Windows."""
        runs = [
            BatchSimulator().run(
                self.locals,
                self.visitors,
                1,
                arena_map=self.arena,
                master_seed=5,
                workers=workers,
            )
            for workers in (None, 2)
        ]
        self.assertEqual(runs[0]["game_seeds"], runs[1]["game_seeds"])
        self.assertEqual(runs[0]["red_scores"], runs[1]["red_scores"])
        self.assertEqual(runs[0]["blue_scores"], runs[1]["blue_scores"])

    @patch.object(BatchSimulator, "ROUND_TICKS", 400)
    def test_the_bonus_reaches_the_round(self) -> None:
        """The same seed plays out differently with the arena's site taken away."""
        red, blue = (list(t.active_roster) for t in (self.locals, self.visitors))
        points = []
        for site in ("Syracuse", ""):
            ctx = load_map_context(self.arena)[0]
            assert ctx is not None
            ctx.site = site
            random.seed(42)
            result, _, _ = BatchSimulator()._simulate_round(red, blue, movement_ctx=ctx)
            points.append((result["red_points"], result["blue_points"]))
        self.assertNotEqual(*points)


class SiteBackfillTest(TestCase):
    def test_known_arenas_get_their_site_and_others_stay_blank(self) -> None:
        migration = importlib.import_module("core.migrations.0007_arenamap_site")
        rows = {
            "Syracuse Laser Tag": "Syracuse",
            "San Marcos Laser Tag": "San Marcos",
            "loveland": "Loveland",
            "My garage": "",
        }
        for name in rows:
            ArenaMap.objects.create(name=name, image="maps/x.png")
        migration.fill_sites(apps, SimpleNamespace())
        for name, site in rows.items():
            self.assertEqual(ArenaMap.objects.get(name=name).site, site)

    def test_the_default_maps_name_a_site(self) -> None:
        self.assertEqual(set(_DEFAULT_MAP_SITES), {name for name, _ in _DEFAULT_MAPS})


class CalibrationHomeTest(SimpleTestCase):
    def test_the_calibration_players_carry_their_home_center(self) -> None:
        train = json.loads(Path(DEFAULT_TRAIN).read_text(encoding="utf-8"))
        test = json.loads(Path(DEFAULT_TEST).read_text(encoding="utf-8"))
        red, _ = cal.used_lineups(train, test, limit=1)[0]
        for _, player in red:
            self.assertEqual(player.home_site, train["homes"].get(player.id, ""))
