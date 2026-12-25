"""Tests for ``scripts/lfstats_import/tournament_templates.py``."""

import importlib.util
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType
from unittest import TestCase


def _load() -> ModuleType:
    path = (
        Path(__file__).resolve().parent.parent
        / "scripts"
        / "lfstats_import"
        / "tournament_templates.py"
    )
    spec = importlib.util.spec_from_file_location("lfstats_tournament_templates", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses look their own module up while they are being built.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tt = _load()

POSITIONS = ("commander", "heavy", "scout", "scout", "medic", "ammo")


def _row(callsign: str, position: str, mvp: float = 10.0, **extra: object) -> dict:
    return {
        "ipl_id": f"#{callsign}",
        "callsign": callsign,
        "position": position,
        "mvp": mvp,
        "is_mercenary": False,
        **extra,
    }


def _game(red: list[dict], blue: list[dict]) -> dict:
    return {
        "teams": [
            {"competition_team": "Reds", "players": red},
            {"competition_team": "Blues ", "players": blue},
        ]
    }


def _side(prefix: str) -> list[dict]:
    return [_row(f"{prefix}{i}", position) for i, position in enumerate(POSITIONS)]


class RatingTests(TestCase):
    def test_an_average_player_is_50(self) -> None:
        self.assertEqual(tt.rating([1.0] * 20), 50)

    def test_more_games_move_the_rating_further(self) -> None:
        self.assertLess(50, tt.rating([2.0]))
        self.assertLess(tt.rating([2.0]), tt.rating([2.0] * 20))

    def test_no_games_is_average_and_extremes_are_clamped(self) -> None:
        self.assertEqual(tt.rating([]), 50)
        self.assertEqual(tt.rating([0.0] * 50), tt.MIN_RATING)
        self.assertEqual(tt.rating([50.0] * 50), tt.MAX_RATING)


class PreferredRolesTests(TestCase):
    def test_second_position_needs_a_fifth_of_the_games(self) -> None:
        self.assertEqual(
            tt.preferred_roles(Counter(scout=8, medic=2)), ["scout", "medic"]
        )
        self.assertEqual(tt.preferred_roles(Counter(scout=9, medic=2)), ["scout"])
        self.assertEqual(tt.preferred_roles(Counter()), [])


class PickStartersTests(TestCase):
    def test_fills_the_slots_with_the_most_games_in_position(self) -> None:
        # The first player leads both Commander and Heavy; only the Heavy games can
        # not be covered by anyone else.
        candidates = [
            Counter(commander=10, heavy=9),
            Counter(commander=8),
            Counter(scout=5),
            Counter(scout=5),
            Counter(medic=5),
            Counter(ammo=5),
            Counter(scout=1),
        ]
        self.assertEqual(tt.pick_starters(candidates), [1, 0, 2, 3, 4, 5])


class BuildTemplateTests(TestCase):
    event = tt.Event("cup_2020", "Cup 2020", 2020, "Here", "round_robin", 2)

    def test_rosters_come_from_the_games_when_there_are_none(self) -> None:
        template = tt.build_template(self.event, [], [_game(_side("r"), _side("b"))])
        self.assertEqual([t["name"] for t in template["teams"]], ["Blues", "Reds"])
        reds = template["teams"][1]["players"]
        self.assertEqual({p["name"] for p in reds}, {f"r{i}" for i in range(6)})
        self.assertEqual([p["slot"] for p in reds], [name for name, _ in tt.SLOTS])
        self.assertEqual({p["rating"] for p in reds}, {50})
        self.assertEqual(template["rrde_combo"], "")

    def test_legacy_games_match_by_callsign_and_use_the_legacy_mvp(self) -> None:
        red = [
            {**p, "ipl_id": None, "mvp": None, "legacy_mvp": 20.0} for p in _side("r")
        ]
        blue = [
            {**p, "ipl_id": None, "mvp": None, "legacy_mvp": 10.0} for p in _side("b")
        ]
        teams = [
            {
                "name": "Reds (Pool A)",
                "players": [
                    {"ipl_id": "L-1", "callsign": f"R {i}", "is_mercenary": False}
                    for i in range(6)
                ],
            }
        ]
        template = tt.build_template(self.event, teams, [_game(red, blue)])
        self.assertEqual(template["teams"][0]["name"], "Reds")
        self.assertTrue(all(p["rating"] > 50 for p in template["teams"][0]["players"]))

    def test_a_mercenary_plays_only_when_members_run_out(self) -> None:
        red = _side("r")
        red[0]["is_mercenary"] = True
        subs = [*red[1:], _row("late", "commander", is_mercenary=False)]
        short = tt.build_template(self.event, [], [_game(red, _side("b"))])
        full = tt.build_template(
            self.event, [], [_game(red, _side("b")), _game(subs, _side("b"))]
        )
        self.assertIn("r0", [p["name"] for p in short["teams"][1]["players"]])
        self.assertNotIn("r0", [p["name"] for p in full["teams"][1]["players"]])

    def test_two_players_with_one_callsign_get_distinct_names(self) -> None:
        red = _side("r")
        red[1]["callsign"] = red[0]["callsign"]
        template = tt.build_template(self.event, [], [_game(red, _side("b"))])
        names = [p["name"] for p in template["teams"][1]["players"]]
        self.assertEqual(len(set(names)), 6)

    def test_a_trio_has_no_slots_roles_or_mercenaries(self) -> None:
        event = tt.Event("trios", "T", 2026, "Here", "trios", 2, group_matches=12)
        trio = {
            "name": " Reds ",
            "players": [
                {"ipl_id": f"#r{i}", "callsign": f"r{i}", "is_mercenary": i == 3}
                for i in (2, 0, 1, 3)
            ],
        }
        games = [_game(_side("r"), _side("b"))]
        template = tt.build_template(event, [trio], games)
        self.assertEqual((template["group_matches"], template["rrde_combo"]), (12, ""))
        (team,) = template["teams"]
        self.assertEqual(team["name"], "Reds")
        self.assertEqual([p["name"] for p in team["players"]], ["r0", "r1", "r2"])
        self.assertEqual({p["slot"] for p in team["players"]}, {""})
        self.assertEqual([p["preferred_roles"] for p in team["players"]], [[], [], []])
