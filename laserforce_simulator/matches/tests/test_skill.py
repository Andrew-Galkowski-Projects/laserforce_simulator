"""CAL-07: the Skill rating and the edge it gives in the hit roll."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase

from matches.sim_helpers.skill import (
    SKILL_AREAS,
    SKILL_WEIGHT,
    skill_edge,
    skill_rating,
)
from matches.simulation.entrypoints import _SIMULATION_STATS


def _player(**stats: int) -> SimpleNamespace:
    return SimpleNamespace(**{s: 50 for s in _SIMULATION_STATS} | stats)


class TestSkillRating(TestCase):
    def test_shares_are_the_talks_and_add_up_to_one(self) -> None:
        self.assertEqual(
            [share for share, _ in SKILL_AREAS.values()],
            [0.35, 0.25, 0.15, 0.10, 0.10, 0.05],
        )
        self.assertAlmostEqual(sum(share for share, _ in SKILL_AREAS.values()), 1.0)

    def test_every_area_stat_reaches_the_round(self) -> None:
        for _, stats in SKILL_AREAS.values():
            self.assertLessEqual(set(stats), set(_SIMULATION_STATS))

    def test_an_all_50_player_rates_50(self) -> None:
        self.assertAlmostEqual(skill_rating(_player()), 50.0)

    def test_an_area_moves_the_rating_by_its_share(self) -> None:
        for area, (share, stats) in SKILL_AREAS.items():
            with self.subTest(area=area):
                raised = _player(**{s: 60 for s in stats})
                self.assertAlmostEqual(skill_rating(raised), 50 + 10 * share)

    def test_a_missing_stat_counts_as_50(self) -> None:
        self.assertAlmostEqual(skill_rating(SimpleNamespace(positioning=70)), 55.0)


class TestSkillEdge(TestCase):
    def test_equal_players_have_no_edge(self) -> None:
        self.assertEqual(skill_edge(_player(), _player()), 0.0)

    def test_the_edge_is_the_rating_gap_and_flips_sign(self) -> None:
        good, plain = _player(positioning=90), _player()
        self.assertAlmostEqual(skill_edge(good, plain), 10 * SKILL_WEIGHT)
        self.assertAlmostEqual(skill_edge(plain, good), -10 * SKILL_WEIGHT)
