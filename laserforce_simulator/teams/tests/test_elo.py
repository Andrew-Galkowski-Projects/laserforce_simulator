"""STAT-03 -- ``teams/elo.py`` (pure) and ``teams/elo_orm.py`` (the Rounds it reads)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import TestCase

from conftest import get_shared_manager
from matches.models import GameRound, PlayerRoundState
from teams.elo import ELO_K, ELO_START, EloRound, elo_history
from teams.elo_orm import player_elo_by_round
from teams.models import Player, Team
from teams.services import build_career_stats

User = get_user_model()


def _round(
    round_id: int, red: list[int], blue: list[int], red_points: int, blue_points: int
) -> EloRound:
    return EloRound(round_id, tuple(red), tuple(blue), red_points, blue_points)


class TestEloHistory(unittest.TestCase):
    def test_no_rounds(self) -> None:
        self.assertEqual(elo_history([], 1), {})

    def test_even_sides_move_by_half_of_k(self) -> None:
        rounds = [_round(1, [1, 2], [3, 4], 100, 50)]
        self.assertEqual(elo_history(rounds, 1), {1: ELO_START + ELO_K / 2})
        self.assertEqual(elo_history(rounds, 4), {1: ELO_START - ELO_K / 2})

    def test_a_tie_between_even_sides_moves_nothing(self) -> None:
        self.assertEqual(
            elo_history([_round(1, [1], [2], 70, 70)], 1), {1: float(ELO_START)}
        )

    def test_beating_a_weaker_side_earns_less(self) -> None:
        history = elo_history(
            [_round(n, [1], [2], 100, 50) for n in (1, 2, 3)],
            1,
        )
        gains = [history[1] - ELO_START, history[2] - history[1]]
        gains.append(history[3] - history[2])
        self.assertGreater(gains[0], gains[1])
        self.assertGreater(gains[1], gains[2])
        self.assertGreater(gains[2], 0)

    def test_a_side_is_rated_by_its_players_mean(self) -> None:
        # 1 beats 2, so 1 and 2 average ELO_START: against new players it is even.
        rounds = [_round(1, [1], [2], 9, 1), _round(2, [1, 2], [3, 4], 9, 1)]
        self.assertAlmostEqual(
            elo_history(rounds, 3)[2], ELO_START - ELO_K / 2, places=9
        )

    def test_rounds_of_others_count_but_are_not_listed(self) -> None:
        # 2 loses to 9 first, so 1 earns less for beating 2.
        rounds = [_round(1, [9], [2], 9, 1), _round(2, [1], [2], 9, 1)]
        history = elo_history(rounds, 1)
        self.assertEqual(list(history), [2])
        self.assertLess(history[2], ELO_START + ELO_K / 2)

    def test_a_round_with_an_empty_side_changes_nothing(self) -> None:
        self.assertEqual(
            elo_history([_round(1, [1], [], 100, 0)], 1), {1: float(ELO_START)}
        )


class TestPlayerEloByRound(TestCase):
    def setUp(self) -> None:
        self.user = get_shared_manager()
        self.other = User.objects.create_user(
            email="stat03-other@example.com", password="Str0ng-Passphrase-9"
        )
        self.red = Team.objects.create(name="Elo Red", manager=self.user)
        self.blue = Team.objects.create(name="Elo Blue", manager=self.user)
        self.ace = Player.objects.create(team=self.red, name="Ace")
        self.bolt = Player.objects.create(team=self.blue, name="Bolt")

    def play(
        self,
        red_points: int = 100,
        blue_points: int = 50,
        *,
        manager: AbstractBaseUser | None = None,
        completed: bool = True,
        days: int = 0,
    ) -> GameRound:
        game_round = GameRound.objects.create(
            round_number=1,
            team_red=self.red,
            team_blue=self.blue,
            red_points=red_points,
            blue_points=blue_points,
            is_completed=completed,
            manager=manager or self.user,
        )
        GameRound.objects.filter(pk=game_round.pk).update(
            date_played=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=days)
        )
        for player, color in ((self.ace, "red"), (self.bolt, "blue")):
            PlayerRoundState.objects.create(
                game_round=game_round, player=player, team_color=color, role="scout"
            )
        return game_round

    def test_two_queries_and_the_winner_goes_up(self) -> None:
        game_round = self.play()
        with self.assertNumQueries(2):
            history = player_elo_by_round(self.ace.pk, user=self.user)
        self.assertEqual(history, {game_round.pk: ELO_START + ELO_K / 2})

    def test_rounds_are_replayed_by_date_played(self) -> None:
        # An imported game keeps its real date, so ids are not in play order.
        late = self.play(days=5)
        early = self.play(red_points=10, days=1)
        history = player_elo_by_round(self.ace.pk, user=self.user)
        self.assertEqual(list(history), [early.pk, late.pk])
        self.assertEqual(history[early.pk], ELO_START - ELO_K / 2)

    def test_leaves_out_other_accounts_and_unfinished_rounds(self) -> None:
        self.play(manager=self.other)
        self.play(completed=False)
        self.assertEqual(player_elo_by_round(self.ace.pk, user=self.user), {})

    def test_career_trends_line_up_with_the_points_trend(self) -> None:
        self.play(days=1)
        self.play(manager=self.other, days=2)  # not rated: the Elo stays
        self.play(red_points=10, days=3)
        result = build_career_stats(
            self.ace, min_rounds=0, display="mean", user=self.user
        )
        self.assertEqual([n for n, _ in result["trend"]], [1, 2, 3])
        self.assertEqual([n for n, _ in result["mvp_trend"]], [1, 2, 3])
        first, second, third = [elo for _, elo in result["elo_trend"]]
        self.assertEqual(first, ELO_START + ELO_K / 2)
        self.assertEqual(second, first)
        self.assertLess(third, first)

    def test_no_rounds_gives_empty_trends(self) -> None:
        result = build_career_stats(
            self.ace, min_rounds=0, display="mean", user=self.user
        )
        self.assertEqual(result["mvp_trend"], [])
        self.assertEqual(result["elo_trend"], [])
