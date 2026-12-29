"""HX-03: the pure builder of the single-Round player PDF (no DB)."""

from __future__ import annotations

import base64
import re
import unittest
import zlib

from matches.sim_helpers.pdf_report import (
    build_round_player_report,
    player_stat_groups,
)
from matches.tests.conftest import pdf_images_per_page

_STREAM = re.compile(rb"stream\r?\n(.*?)~>\s*endstream", re.DOTALL)


def _pdf_text(pdf: bytes) -> str:
    """The text the page streams draw (ReportLab writes ASCII85 + Flate)."""
    drawn = []
    for raw in _STREAM.findall(pdf):
        page = zlib.decompress(base64.a85decode(raw.strip()))
        drawn += re.findall(rb"\((.*?)(?<!\\)\) Tj", page)
    return b" ".join(drawn).decode("latin-1")


def _player(**overrides: object) -> dict:
    return {
        "name": "Ace",
        "team_color": "red",
        "is_eliminated": False,
        "eliminated_timestamp": "",
        "points_scored": 5120,
        "mvp": 12.5,
        "accuracy": 42,
        "tags_made": 30,
        "times_tagged": 12,
        "follow_up_shots": 7,
        "reaction_shots": 8,
        "final_medic_hits": 9,
        "missiles_landed": 1,
        "starting_missiles": 5,
        "times_missiled": 2,
        "final_lives": 3,
        "final_shots": 17,
        "final_special": 4,
        "specials_used": 3,
        "resupplies_given": 6,
        "combo_resupply_count": 2,
        **overrides,
    }


def _data(**overrides: object) -> dict:
    line = {"1": [(0.0, 0), (5.0, 1), (900.0, 1)]}
    return {
        "round_id": 9,
        "round_label": "Round 1 of 2",
        "date_played": "Dec 29, 2026 18:00",
        "map_name": None,
        "red_team_name": "Comets",
        "blue_team_name": "Vipers",
        "red_points": 100,
        "blue_points": 50,
        "team_name": "Comets",
        "role_label": "Scout",
        "player": _player(),
        "events": [
            {"time": "00:05", "type": "Tag", "text": "Ace tagged Bolt", "points": 100}
        ],
        "chart_series": {
            "players": [{"id": 1, "name": "Ace", "team": "red"}],
            "shots": line,
            "lives": line,
            "points": line,
            "sp": line,
        },
        **overrides,
    }


class TestPlayerStatGroups(unittest.TestCase):
    def test_matches_the_player_page(self) -> None:
        self.assertEqual(
            player_stat_groups(_player(), has_counters=True),
            [
                (
                    "Score",
                    [
                        ("Points", "5,120"),
                        ("MVP", "12.50"),
                        ("Accuracy", "42%"),
                        ("Hit Diff", "2.50"),
                    ],
                ),
                (
                    "Combat",
                    [
                        ("Tags made", "30"),
                        ("Times tagged", "12"),
                        ("Follow-up shots", "7"),
                        ("Reaction shots", "8"),
                        ("Medic hits", "9"),
                        ("Missiles landed", "1/5"),
                        ("Times missiled", "2"),
                    ],
                ),
                (
                    "Resources",
                    [
                        ("Lives left", "3"),
                        ("Shots left", "17"),
                        ("SP left", "4"),
                        ("Specials used", "3"),
                        ("Resupplies given", "6"),
                        ("Combo resupplies", "2"),
                    ],
                ),
            ],
        )

    def test_unknown_values_are_dashes(self) -> None:
        player = _player(times_tagged=0, starting_missiles=0, missiles_landed=0)
        stats = dict(
            stat
            for _title, group in player_stat_groups(player, has_counters=False)
            for stat in group
        )
        for label in ("Hit Diff", "Lives left", "Shots left"):
            self.assertEqual(stats[label], "\u2014")
        self.assertEqual(stats["Missiles landed"], "0")


class TestBuildRoundPlayerReport(unittest.TestCase):
    def test_header_stats_and_timeline_are_drawn(self) -> None:
        text = _pdf_text(build_round_player_report(_data(), watermark=False))
        for part in ("Ace", "Scout", "Comets", "5,120", "00:05", "+100"):
            self.assertIn(part, text)
        self.assertIn("Survived", text)
        self.assertNotIn("[Simulated]", text)

    def test_watermark_is_on_every_page(self) -> None:
        events = _data()["events"] * 120
        pdf = build_round_player_report(_data(events=events), watermark=True)
        pages = pdf_images_per_page(pdf)
        self.assertGreater(len(pages), 2)
        self.assertEqual(_pdf_text(pdf).count("[Simulated]"), len(pages))

    def test_the_four_charts_sit_on_the_first_page(self) -> None:
        pdf = build_round_player_report(_data(), watermark=False)
        self.assertEqual(pdf_images_per_page(pdf)[0], 4)

    def test_a_log_without_counters_draws_two_charts(self) -> None:
        data = _data()
        del data["chart_series"]["shots"], data["chart_series"]["lives"]
        pdf = build_round_player_report(data, watermark=False)
        self.assertEqual(sum(pdf_images_per_page(pdf)), 2)

    def test_elimination_time_and_empty_timeline(self) -> None:
        player = _player(is_eliminated=True, eliminated_timestamp="09:12")
        pdf = build_round_player_report(_data(player=player, events=[]), watermark=True)
        text = _pdf_text(pdf)
        self.assertIn("Eliminated at 09:12", text)
        self.assertIn("No events for this player", text)

    def test_markup_in_names_is_drawn_as_text(self) -> None:
        events = [{"time": "00:05", "type": "Tag", "text": "<b>x & y", "points": 0}]
        data = _data(player=_player(name="<i>Ace"), team_name="A & <B", events=events)
        # ReportLab splits the text around each escaped character.
        pdf = build_round_player_report(data, watermark=False)
        text = _pdf_text(pdf).replace(" ", "")
        self.assertIn("<i>Ace", text)
        self.assertIn("A&<B", text)
        self.assertIn("<b>x&y", text)
