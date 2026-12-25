"""LG-02x-2 — the pure Trios / Duos math in ``matches.group_play``."""

from __future__ import annotations

from collections import Counter
from itertools import combinations

from django.test import SimpleTestCase

from laserforce_simulator.testing import run_project_python
from matches.draw import ROLE_SLOTS, deal_tiers
from matches.group_play import (
    SLOT_SETS,
    even_match_count,
    group_schedule,
    role_plan,
)


def _members(groups: int, size: int) -> dict[int, tuple[int, ...]]:
    return {g: tuple(g * 10 + i for i in range(size)) for g in range(groups)}


class EvenMatchCountTests(SimpleTestCase):
    def test_keeps_a_count_that_divides_and_raises_one_that_does_not(self) -> None:
        self.assertEqual(even_match_count(9, 3, 12), 12)
        self.assertEqual(even_match_count(9, 3, 10), 12)
        self.assertEqual(even_match_count(16, 2, 9), 9)
        self.assertEqual(even_match_count(16, 2, 10), 12)
        self.assertEqual(even_match_count(4, 3, 0), 1)


class GroupScheduleTests(SimpleTestCase):
    def test_everyone_plays_equally_often_and_never_twice_at_once(self) -> None:
        for groups, size, each in ((9, 3, 12), (4, 3, 5), (16, 2, 9), (7, 2, 6)):
            with self.subTest(groups=groups, size=size):
                fixtures = group_schedule(list(range(groups)), size, each)
                played = Counter(g for f in fixtures for g in f.side_a + f.side_b)
                self.assertEqual(played, dict.fromkeys(range(groups), each))
                for fixture in fixtures:
                    self.assertEqual(len(fixture.side_a), 6 // size)
                    self.assertEqual(len(fixture.side_b), 6 // size)
                by_round: dict[int, list[int]] = {}
                for f in fixtures:
                    by_round.setdefault(f.round_number, []).extend(f.side_a + f.side_b)
                for playing in by_round.values():
                    self.assertEqual(len(playing), len(set(playing)))

    def test_nine_trios_rotate_partners_as_at_syracuse(self) -> None:
        """The real event: 27 Matches, every pair partners once or twice."""
        fixtures = group_schedule(list(range(9)), 3, 12)
        self.assertEqual(len(fixtures), 27)
        partners = Counter(
            tuple(sorted(side)) for f in fixtures for side in (f.side_a, f.side_b)
        )
        self.assertEqual(set(partners), set(combinations(range(9), 2)))
        self.assertLessEqual(max(partners.values()), 2)

    def test_same_field_same_schedule(self) -> None:
        self.assertEqual(
            group_schedule(list(range(8)), 3, 6), group_schedule(list(range(8)), 3, 6)
        )

    def test_rejects_a_field_it_cannot_schedule(self) -> None:
        for groups, size, each in ((3, 3, 4), (5, 2, 6), (41, 3, 4), (9, 3, 10)):
            with self.subTest(groups=groups, size=size, each=each):
                with self.assertRaises(ValueError):
                    group_schedule(list(range(groups)), size, each)


class RolePlanTests(SimpleTestCase):
    def _plan(self, groups: int, size: int, each: int) -> tuple[list, list, dict]:
        members = _members(groups, size)
        fixtures = [
            (f.side_a, f.side_b)
            for f in group_schedule(list(range(groups)), size, each)
        ]
        return fixtures, role_plan(fixtures, members), members

    def test_every_round_fields_the_whole_side(self) -> None:
        for size in (3, 2):
            fixtures, plan, members = self._plan(9 if size == 3 else 8, size, 12)
            for sides, roles in zip(fixtures, plan):
                for side, side_roles in zip(sides, roles):
                    everyone = sorted(p for g in side for p in members[g])
                    for slots in (side_roles.round1, side_roles.round2):
                        self.assertEqual(set(slots), set(ROLE_SLOTS))
                        self.assertEqual(sorted(slots.values()), everyone)

    def test_a_sub_group_plays_one_slot_set_per_round_and_changes_it(self) -> None:
        fixtures, plan, members = self._plan(6, 2, 6)
        sets = {frozenset(s) for s in SLOT_SETS[2]}
        for sides, roles in zip(fixtures, plan):
            for side, side_roles in zip(sides, roles):
                for group in side:
                    first, second = (
                        frozenset(s for s, p in slots.items() if p in members[group])
                        for slots in (side_roles.round1, side_roles.round2)
                    )
                    self.assertIn(first, sets)
                    self.assertIn(second, sets)
                    self.assertNotEqual(first, second)

    def _role_counts(self, plan: list) -> dict[str, set[int]]:
        counts = Counter(
            (player, slot.split("_")[0])
            for roles in plan
            for side_roles in roles
            for slots in (side_roles.round1, side_roles.round2)
            for slot, player in slots.items()
        )
        spread: dict[str, set[int]] = {}
        for (_player, role), n in counts.items():
            spread.setdefault(role, set()).add(n)
        return spread

    def test_trios_play_every_role_equally_as_at_syracuse(self) -> None:
        _, plan, _ = self._plan(9, 3, 12)
        self.assertEqual(
            self._role_counts(plan),
            {
                "commander": {4},
                "heavy": {4},
                "scout": {8},
                "medic": {4},
                "ammo": {4},
            },
        )

    def test_duos_are_within_one_round_of_equal(self) -> None:
        _, plan, _ = self._plan(16, 2, 9)
        for role, spread in self._role_counts(plan).items():
            target = 6 if role == "scout" else 3
            self.assertLessEqual(max(abs(n - target) for n in spread), 1, role)


class DealTiersTests(SimpleTestCase):
    def test_each_trio_gets_one_player_per_tier(self) -> None:
        pool = [(i, 90.0 - i) for i in range(12)]
        plans = deal_tiers(pool, 3)
        self.assertEqual([p.tiers for p in plans], [(1, 2, 3)] * 4)
        self.assertEqual(
            sorted(i for p in plans for i in p.player_ids), list(range(12))
        )
        totals = [sum(90 - i for i in p.player_ids) for p in plans]
        self.assertLessEqual(max(totals) - min(totals), 3)

    def test_rejects_a_pool_that_does_not_divide(self) -> None:
        with self.assertRaises(ValueError):
            deal_tiers([(1, 50.0)], 2)


class TestNoDjangoImportsLeaked(SimpleTestCase):
    def test_pure_module_does_not_pull_in_django(self) -> None:
        result = run_project_python(
            "import sys, matches.group_play\n"
            "print([m for m in sys.modules if m.split('.')[0] == 'django'"
            " or m == 'matches.models'])"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")
