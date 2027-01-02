"""CAL-07: the Skill rating and the edge it gives in the hit roll."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from matches.sim_helpers.mechanics import choose_tag_target
from matches.sim_helpers.skill import (
    STAT_WEIGHTS,
    overall_rating,
    HESITATION,
    HESITATION_MAX,
    SKILL_AREAS,
    SKILL_WEIGHT,
    hesitation_chance,
    medic_hunt_chance,
    missile_weight,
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


class TestOverallRating(TestCase):
    def test_equal_stats_give_exactly_that_number(self) -> None:
        for value in (0, 37, 50, 100):
            stats = dict.fromkeys(STAT_WEIGHTS, value)
            self.assertEqual(overall_rating(stats), value)

    def test_awareness_counts_for_half_and_positioning_for_a_tenth(self) -> None:
        for area, share in (("awareness", 0.5), ("positioning", 0.1)):
            stats = dict.fromkeys(STAT_WEIGHTS, 50)
            stats |= dict.fromkeys(SKILL_AREAS[area][1], 100)
            self.assertAlmostEqual(overall_rating(stats), 50 + 50 * share)

    def test_a_stat_outside_the_areas_does_not_count(self) -> None:
        stats = dict.fromkeys(STAT_WEIGHTS, 50) | {"Offensive_synergy": 100}
        self.assertEqual(overall_rating(stats), 50)


class TestSkillEdge(TestCase):
    def test_equal_players_have_no_edge(self) -> None:
        self.assertEqual(skill_edge(_player(), _player()), 0.0)

    def test_the_edge_is_the_rating_gap_and_flips_sign(self) -> None:
        good, plain = _player(positioning=90), _player()
        self.assertAlmostEqual(skill_edge(good, plain), 10 * SKILL_WEIGHT)
        self.assertAlmostEqual(skill_edge(plain, good), -10 * SKILL_WEIGHT)


def _rated(role: str, rating: float) -> SimpleNamespace:
    """A *role* player whose every stat, and so whose Skill rating, is *rating*."""
    return SimpleNamespace(role=role, **{s: rating for s in _SIMULATION_STATS})


class TestHesitation(TestCase):
    """CAL-08: a weaker player passes up more of the shots it could take."""

    def test_an_average_player_hesitates_at_its_roles_base_rate(self) -> None:
        for role, (base, _) in HESITATION.items():
            with self.subTest(role=role):
                self.assertAlmostEqual(hesitation_chance(_rated(role, 50)), base)

    def test_a_better_player_hesitates_less(self) -> None:
        for role in HESITATION:
            with self.subTest(role=role):
                self.assertLess(
                    hesitation_chance(_rated(role, 52)),
                    hesitation_chance(_rated(role, 48)),
                )

    def test_the_chance_stays_in_range_at_the_extremes(self) -> None:
        self.assertEqual(hesitation_chance(_rated("heavy", 100)), 0.0)
        self.assertEqual(hesitation_chance(_rated("heavy", 0)), HESITATION_MAX)


class TestMissileWeight(TestCase):
    """CAL-08: better Commanders and Heavies go for missiles more often."""

    def test_an_average_player_keeps_the_base_weight(self) -> None:
        self.assertEqual(missile_weight(_rated("heavy", 50), 14), 14)

    def test_seven_points_of_rating_double_or_halve_it(self) -> None:
        self.assertEqual(missile_weight(_rated("heavy", 57), 14), 28)
        self.assertEqual(missile_weight(_rated("heavy", 43), 14), 7)


class TestMedicHunt(TestCase):
    """CAL-08: a better player goes for an Active enemy Medic in sight."""

    def _enemy(self, role: str, active: bool = True) -> SimpleNamespace:
        return SimpleNamespace(
            role=role,
            team_color="blue",
            final_lives=5,
            tag_id_key=f"blue_{role}",
            is_active_at=lambda second: active,
            is_taggable_at=lambda second: True,
        )

    def _pick(self, rating: float, roll: float, enemies: list) -> SimpleNamespace:
        actor = _rated("scout", rating)
        actor.team_color, actor.final_shots = "red", 10
        actor.last_tagged_id = None
        with (
            patch("matches.sim_helpers.mechanics.may_tag", return_value=True),
            patch("matches.sim_helpers.mechanics.random.random", return_value=roll),
        ):
            return choose_tag_target(
                actor, enemies, 100, los_filter=lambda a, seen, ctx: seen
            )

    def test_a_good_player_picks_the_medic_over_another_active_enemy(self) -> None:
        heavy, medic = self._enemy("heavy"), self._enemy("medic")
        self.assertIs(self._pick(65, 0.2, [heavy, medic]), medic)

    def test_the_same_roll_leaves_a_weak_player_on_the_other_enemy(self) -> None:
        heavy, medic = self._enemy("heavy"), self._enemy("medic")
        self.assertEqual(medic_hunt_chance(_rated("scout", 45)), 0.0)
        self.assertIs(self._pick(45, 0.2, [heavy, medic]), heavy)

    def test_a_downed_medic_is_not_hunted(self) -> None:
        heavy, medic = self._enemy("heavy"), self._enemy("medic", active=False)
        self.assertIs(self._pick(65, 0.0, [heavy, medic]), heavy)
