"""LG-02x-3 — Tournament pool play as real events run it: 1 to 3 round robins,
an optional Split pool, and finals that every Team enters.

Sims are random and shortened, so nothing here asserts who wins.
"""

from __future__ import annotations

import random
from collections import Counter
from unittest.mock import patch

from django.test import TestCase

from matches.models import Tournament, TournamentParticipant
from matches.simulation import BatchSimulator
from matches.tests.league_api_fixtures import make_teams
from matches.tournament_engine import play_next_node
from matches.tournament_services.detail import build_tournament_detail

_FAST_TICKS = 20


def _active(n: int, **fields: object) -> Tournament:
    t = Tournament.objects.create(
        name="Pool Cup", **{"format": "round_robin", **fields}
    )
    for seed, team in enumerate(make_teams("P", n), start=1):
        TournamentParticipant.objects.create(tournament=t, team=team, seed=seed)
    t.lock_and_build()
    t.refresh_from_db()
    return t


def _play(t: Tournament, count: int | None = None) -> None:
    """Play ``count`` nodes, or to the end."""
    random.seed(42)
    with patch.object(BatchSimulator, "ROUND_TICKS", _FAST_TICKS):
        while count is None or count > 0:
            if play_next_node(t) is None:
                break
            count = None if count is None else count - 1
    t.refresh_from_db()


def _pairs(t: Tournament) -> Counter[frozenset[int]]:
    return Counter(
        frozenset({n.team_a_id, n.team_b_id})
        for n in t.nodes.filter(bracket_type="round_robin")
    )


class RoundRobinLegsTests(TestCase):
    def test_default_is_the_double_round_robin(self) -> None:
        self.assertEqual(set(_pairs(_active(4)).values()), {2})

    def test_each_pair_meets_once_per_leg(self) -> None:
        for legs in (1, 3):
            with self.subTest(legs=legs):
                self.assertEqual(set(_pairs(_active(4, rr_legs=legs)).values()), {legs})

    def test_a_single_round_robin_completes(self) -> None:
        t = _active(4, rr_legs=1)
        _play(t)
        self.assertEqual(t.state, "completed")
        self.assertEqual(t.nodes.count(), 6)


class SplitPoolTests(TestCase):
    def test_waits_for_the_last_leg_then_plays_inside_each_half(self) -> None:
        t = _active(6, rr_legs=1, split_pool="halves")
        _play(t, 14)
        self.assertEqual(t.nodes.count(), 15)
        _play(t, 1)
        self.assertEqual(t.state, "active")
        self.assertIsNone(t.champion)
        self.assertEqual(t.nodes.count(), 21)

        top = {row.team_id for row in t.round_robin_standings()[:3]}
        split = t.nodes.filter(bracket_round__gt=5)
        self.assertEqual({n.bracket_round for n in split}, {6, 7, 8})
        for node in split:
            self.assertEqual(node.team_a_id in top, node.team_b_id in top)
            self.assertIsNotNone(node.seed_a)

    def test_alternating_halves_split_odd_and_even_ranks(self) -> None:
        t = _active(4, rr_legs=1, split_pool="alternating")
        _play(t, 6)
        ranked = [row.team_id for row in t.round_robin_standings()]
        split = {
            frozenset({n.team_a_id, n.team_b_id})
            for n in t.nodes.filter(winner__isnull=True)
        }
        self.assertEqual(split, {frozenset(ranked[::2]), frozenset(ranked[1::2])})

    def test_the_round_robin_is_crowned_after_the_split_pool(self) -> None:
        t = _active(4, rr_legs=1, split_pool="halves")
        _play(t)
        self.assertEqual(t.state, "completed")
        self.assertEqual(t.nodes.count(), 8)
        self.assertEqual(t.champion_id, t.round_robin_standings()[0].team_id)

    def test_finals_wait_for_the_split_pool(self) -> None:
        t = _active(4, format="round_robin_double_elim", rr_legs=1, split_pool="halves")
        _play(t, 6)
        self.assertFalse(t.nodes.exclude(bracket_type="round_robin").exists())
        _play(t, 2)
        self.assertTrue(t.nodes.exclude(bracket_type="round_robin").exists())


class EveryTeamAdvancesTests(TestCase):
    def test_no_advancer_count_means_the_whole_field(self) -> None:
        # 5 and 6 are not powers of two: the top seeds get byes.
        for n in (5, 6):
            with self.subTest(n=n):
                t = _active(n, format="round_robin_double_elim", rr_legs=1)
                self.assertEqual((t.wb_advancers, t.lb_advancers), (n, 0))
                _play(t)
                self.assertEqual(t.state, "completed")
                self.assertIsNotNone(t.champion)
                first = t.nodes.filter(bracket_type="winners", bracket_round=1)
                entered = {
                    i for node in first for i in (node.team_a_id, node.team_b_id)
                }
                self.assertEqual(
                    entered - {None}, {p.team_id for p in t.participants.all()}
                )


class CrosstableLegTests(TestCase):
    def _cells(self, t: Tournament) -> dict[tuple[int, int], dict]:
        return {
            (row["team"]["id"], cell["opponent_team_id"]): cell
            for row in build_tournament_detail(t)["rr_crosstable"]
            for cell in row["cells"]
            if cell
        }

    def _legs(self, cell: dict) -> list[str]:
        return [k for k in ("leg1", "leg2", "leg3", "leg4") if cell[k]]

    def test_a_leg_without_a_partner_shows_from_both_sides(self) -> None:
        t = _active(4, rr_legs=1)
        _play(t, 6)
        for (row, col), cell in self._cells(t).items():
            self.assertEqual(self._legs(cell), ["leg1"])
            mirror = self._cells(t)[(col, row)]["leg1"]
            self.assertEqual(cell["leg1"]["team_score"], mirror["opp_score"])
            self.assertEqual(cell["leg1"]["match_team"], mirror["match_opp"])

    def test_three_legs(self) -> None:
        for (row, col), cell in self._cells(_active(4, rr_legs=3)).items():
            expected = ["leg1", "leg3"] if row < col else ["leg2", "leg3"]
            self.assertEqual(self._legs(cell), expected)

    def test_two_legs_keep_one_per_side(self) -> None:
        for (row, col), cell in self._cells(_active(4)).items():
            self.assertEqual(self._legs(cell), ["leg1"] if row < col else ["leg2"])

    def test_split_pool_match_is_the_next_leg(self) -> None:
        t = _active(4, rr_legs=1, split_pool="halves")
        _play(t)
        cells = self._cells(t)
        met_twice = [key for key, cell in cells.items() if cell["leg2"]]
        # Two Split pool Matches, each on one side of its pair.
        self.assertEqual(len(met_twice), 2)
        for row, col in met_twice:
            self.assertEqual(self._legs(cells[(col, row)]), ["leg1"])
