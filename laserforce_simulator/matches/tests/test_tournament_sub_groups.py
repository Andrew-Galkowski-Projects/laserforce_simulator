"""LG-02x-2 — Trios / Duos Tournaments end to end: create, pool, Sub-groups,
lock, roles, table and champion, through the API and the engine."""

from __future__ import annotations

from collections import Counter, defaultdict
from unittest.mock import patch

from django.core.exceptions import ValidationError

from matches.draw import ROLE_SLOTS
from matches.models import (
    BracketNode,
    GameRound,
    Match,
    PlayerRoundState,
    SeriesMatch,
    Tournament,
    TournamentPlayerEntry,
)
from matches.simulation import BatchSimulator
from matches.tests.league_api_fixtures import LeagueApiTestCase
from matches.tournament_engine import play_next_node
from matches.tournament_groups import (
    build_group_role_hook,
    complete_group_play_if_finished,
    sub_group_standings,
)
from matches.tournament_services.sub_groups import add_sub_group, draw_sub_groups
from teams.models import Player, Team

_FAST_TICKS = 20


class _SubGroupCase(LeagueApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Team.objects.create(name="Home", manager=self.user_a)

    def tournament(self, fmt: str = "trios", players: int = 0, **fields) -> Tournament:
        t = Tournament.objects.create(
            name="Cup",
            format=fmt,
            team_assembly="player_pool",
            manager=self.user_a,
            **{"group_matches": 2, **fields},
        )
        self.pool(t, players)
        return t

    def pool(self, t: Tournament, count: int, prefix: str = "P") -> list[Player]:
        home = Team.objects.create(name="Home", manager=self.user_a)
        players = [
            Player.objects.create(team=home, name=f"{prefix}{i}", accuracy=90 - i)
            for i in range(count)
        ]
        for player in players:
            TournamentPlayerEntry.objects.create(tournament=t, player=player)
        return players

    def url(self, t: Tournament, suffix: str = "") -> str:
        return f"/api/tournaments/{t.id}/{suffix}"

    def register(self, t: Tournament, players: list[Player], **body):
        return self.api.post(
            self.url(t, "sub-groups/"),
            {"player_ids": [p.id for p in players], **body},
            format="json",
        )


class CreateTests(_SubGroupCase):
    def _post(self, **body):
        return self.api.post(
            "/api/tournaments/", {"name": "Cup", **body}, format="json"
        )

    def test_trios_start_with_an_empty_pool_and_twelve_matches_each(self) -> None:
        data = self.ok(self._post(format="trios"), 201)
        self.assertEqual(
            (data["format_label"], data["team_assembly"], data["group_matches"]),
            ("Trios", "player_pool", 12),
        )
        self.assertEqual((data["pool_size"], data["sub_groups"]), (0, []))
        self.assertIsNone(data["champion_sub_group"])

    def test_group_matches_is_bounded(self) -> None:
        data = self.ok(self._post(format="duos", group_matches=9), 201)
        self.assertEqual(data["group_matches"], 9)
        for value, code in ((0, "min_value"), (25, "max_value")):
            self.error(
                self._post(format="duos", group_matches=value),
                400,
                code,
                "group_matches",
            )

    def test_preset_teams_are_refused(self) -> None:
        self.error(
            self._post(format="trios", team_assembly="preset"),
            400,
            "invalid",
            "team_assembly",
        )

    def test_other_formats_still_default_to_preset(self) -> None:
        self.error(self._post(format="swiss"), 400, "too_few_teams", "teams")


class RegisterAndDrawTests(_SubGroupCase):
    def test_register_names_the_group_after_its_players(self) -> None:
        t = self.tournament("duos", 4)
        players = [e.player for e in t.player_entries.order_by("player_id")]
        data = self.ok(self.register(t, players[:2]), 201)
        (row,) = data["sub_groups"]
        self.assertEqual(row["sub_group"]["name"], "P0 / P1")
        self.assertFalse(row["is_drawn"])
        self.assertEqual([p["player"]["name"] for p in row["players"]], ["P0", "P1"])
        self.assertIsNone(row["average_mvp"])
        data = self.ok(self.register(t, players[2:], name="The Rest"), 201)
        self.assertIn("The Rest", [r["sub_group"]["name"] for r in data["sub_groups"]])

    def test_register_field_errors(self) -> None:
        t = self.tournament("trios", 9)
        players = [e.player for e in t.player_entries.order_by("player_id")]
        outsider = Player.objects.create(team=self.home, name="Outsider")
        self.ok(self.register(t, players[:3], name="A"), 201)
        for chosen, body, code, field in (
            (players[3:5], {}, "wrong_size", "player_ids"),
            (players[2:5], {}, "invalid_choice", "player_ids"),
            ([*players[3:5], outsider], {}, "invalid_choice", "player_ids"),
            (players[3:6], {"name": "A"}, "name_taken", "name"),
        ):
            with self.subTest(code=code):
                self.error(self.register(t, chosen, **body), 400, code, field)
        self.assertEqual(t.sub_groups.count(), 1)

    def test_guards(self) -> None:
        locked = self.tournament("duos", 12, state="active")
        self.error(self.register(locked, []), 409, "tournament_not_setup")
        other = Tournament.objects.create(
            name="Draw",
            format="swiss",
            team_assembly="player_pool",
            manager=self.user_a,
        )
        self.error(self.register(other, []), 400, "invalid")
        foreign = Tournament.objects.create(
            name="X", format="duos", team_assembly="player_pool", manager=self.user_b
        )
        self.error(self.register(foreign, []), 404, "not_found")

    def test_draw_keeps_registered_groups_and_a_redraw_replaces_its_own(self) -> None:
        t = self.tournament("trios", 12)
        players = [e.player for e in t.player_entries.order_by("player_id")]
        self.ok(self.register(t, players[:3], name="Friends"), 201)
        first = self.ok(self.api.post(self.url(t, "draw/")))["sub_groups"]
        second = self.ok(self.api.post(self.url(t, "draw/")))["sub_groups"]
        for rows in (first, second):
            self.assertEqual(len(rows), 4)
            self.assertEqual(sum(not r["is_drawn"] for r in rows), 1)
            self.assertEqual({len(r["players"]) for r in rows}, {3})
        self.assertFalse(t.player_entries.filter(sub_group__isnull=True).exists())
        self.assertFalse(t.participants.exists())
        # Each drawn trio has one of the strongest three left.
        drawn = t.sub_groups.filter(is_drawn=True)
        self.assertTrue(
            all(g.entries.filter(player__in=players[3:6]).count() == 1 for g in drawn)
        )

    def test_draw_needs_whole_groups_and_one_full_match(self) -> None:
        for fmt, count in (("trios", 13), ("trios", 9), ("duos", 10)):
            with self.subTest(fmt=fmt, count=count):
                t = self.tournament(fmt, count)
                self.error(self.api.post(self.url(t, "draw/")), 400, "invalid")
                self.assertFalse(t.sub_groups.exists())

    def test_split_up_and_remove_put_the_others_back(self) -> None:
        t = self.tournament("duos", 12)
        draw_sub_groups(t)
        first, second = t.sub_groups.all()[:2]
        response = self.api.delete(self.url(t, f"sub-groups/{first.id}/"))
        self.assertEqual(response.status_code, 204)
        gone = second.entries.first()
        response = self.api.delete(self.url(t, f"pool/players/{gone.player_id}/"))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(t.sub_groups.count(), 4)
        self.assertEqual(t.player_entries.filter(sub_group__isnull=True).count(), 3)
        self.error(
            self.api.delete(self.url(t, f"sub-groups/{first.id}/")), 404, "not_found"
        )

    def test_there_are_no_tiers_to_edit(self) -> None:
        t = self.tournament("duos", 12)
        entry = t.player_entries.first()
        self.error(
            self.api.patch(
                self.url(t, f"draw/entries/{entry.player_id}/"),
                {"tier": 2},
                format="json",
            ),
            400,
            "invalid",
        )


class LockTests(_SubGroupCase):
    def test_lock_builds_the_schedule_and_rounds_the_match_count_up(self) -> None:
        t = self.tournament("trios", 27, group_matches=10)
        draw_sub_groups(t)
        data = self.ok(self.api.post(self.url(t, "lock/")))
        self.assertEqual((data["state"], data["group_matches"]), ("active", 12))
        self.assertTrue(data["can_play"])
        (group,) = data["brackets"]
        self.assertEqual(group["bracket_type"], "group_play")
        nodes = [n for r in group["rounds"] for n in r["nodes"]]
        self.assertEqual(len(nodes), 27)
        self.assertEqual({n["seed_a"] for n in nodes}, {None})
        for node in t.nodes.select_related("team_a", "team_b"):
            for team in (node.team_a, node.team_b):
                self.assertTrue(team.is_draw_team)
                self.assertEqual(team.manager, self.user_a)
                self.assertEqual(team.roster_errors, [])
                names = team.sub_groups.values_list("name", flat=True)
                self.assertEqual(len(names), 2)
            # The two sides share nobody.
            self.assertFalse(
                node.team_a.sub_groups.filter(side_teams=node.team_b).exists()
            )

    def test_side_team_names_fit_the_column(self) -> None:
        t = self.tournament("duos")
        for i in range(6):
            players = self.pool(t, 2, f"{i}{'x' * 40}")
            add_sub_group(t, players)
        t.lock_and_build()
        longest = max(len(n.team_a.name) for n in t.nodes.select_related("team_a"))
        self.assertLessEqual(longest, 100)

    def test_lock_refuses_an_unfinished_field(self) -> None:
        loose = self.tournament("duos", 12)
        draw_sub_groups(loose)
        self.pool(loose, 1, "Late")
        with self.assertRaisesMessage(ValidationError, "1 pool players are not in"):
            loose.lock_and_build()
        few = self.tournament("trios", 9)
        self.error(self.api.post(self.url(few, "lock/")), 400, "invalid")
        self.assertEqual(few.nodes.count(), 0)

    def test_the_role_hook_gives_everyone_every_role(self) -> None:
        t = self.tournament("trios", 12, group_matches=3)
        draw_sub_groups(t)
        t.lock_and_build()
        counts: dict[int, Counter[str]] = defaultdict(Counter)
        for node in t.nodes.select_related("team_a", "team_b"):
            hook = build_group_role_hook(node)
            for number, teams in (
                (1, (node.team_a, node.team_b)),
                (2, (node.team_b, node.team_a)),
            ):
                hook(number, *teams)
                for team in teams:
                    for slot in ROLE_SLOTS:
                        role = slot.split("_")[0]
                        counts[getattr(team, f"slot_{slot}_id")][role] += 1
        expected = {"commander": 1, "heavy": 1, "scout": 2, "medic": 1, "ammo": 1}
        self.assertEqual(len(counts), 12)
        for player_counts in counts.values():
            self.assertEqual(player_counts, expected)


class StandingsTests(_SubGroupCase):
    def _play(self, node: BracketNode, red: tuple, blue: tuple) -> None:
        """Hand-build ``node``'s Match: per-Round side points, 10 a Player."""
        match = Match.objects.create(
            team_red=node.team_a,
            team_blue=node.team_b,
            red_round1_points=red[0],
            red_round2_points=red[1],
            blue_round1_points=blue[0],
            blue_round2_points=blue[1],
            is_completed=True,
        )
        for number in (1, 2):
            game_round = GameRound.objects.create(
                match=match,
                round_number=number,
                team_red=node.team_a,
                team_blue=node.team_b,
            )
            for team, color in ((node.team_a, "red"), (node.team_b, "blue")):
                for slot in ROLE_SLOTS:
                    PlayerRoundState.objects.create(
                        game_round=game_round,
                        player_id=getattr(team, f"slot_{slot}_id"),
                        team_color=color,
                        role=slot.split("_")[0],
                        points_scored=10,
                    )
        winner = match.winner or node.team_a
        SeriesMatch.objects.create(node=node, match=match, game_number=1, winner=winner)
        node.winner = winner
        node.save(update_fields=["winner"])

    def test_both_partners_score_the_side_result_but_their_own_points(self) -> None:
        t = self.tournament("trios", 12, group_matches=2)
        draw_sub_groups(t)
        t.lock_and_build()
        first, second = t.nodes.select_related("team_a", "team_b")
        # Split Rounds, side A ahead on total points: 2 + 2 against 2.
        self._play(first, (100, 40), (50, 60))
        rows = {r.sub_group.id: r for r in sub_group_standings(t)}
        winners = set(first.team_a.sub_groups.values_list("id", flat=True))
        for group_id, row in rows.items():
            won = group_id in winners
            self.assertEqual(row.points, 4 if won else 2)
            self.assertEqual((row.wins, row.losses), (1, 0) if won else (0, 1))
            self.assertEqual((row.matches_played, row.round_wins), (1, 1))
            self.assertEqual(row.total_score, 3 * 2 * 10)
            self.assertEqual({p.rounds for p in row.players}, {2})
            self.assertEqual({p.points for p in row.players}, {20})

        complete_group_play_if_finished(t)
        self.assertEqual(t.state, "active")
        self._play(second, (100, 100), (50, 50))
        complete_group_play_if_finished(t)
        t.refresh_from_db()
        self.assertEqual(t.state, "completed")
        self.assertEqual(t.champion_sub_group, sub_group_standings(t)[0].sub_group)
        self.assertIsNone(t.champion)
        data = self.ok(self.api.get(self.url(t)))
        self.assertEqual(data["champion_sub_group"]["id"], t.champion_sub_group_id)
        self.assertEqual([r["rank"] for r in data["sub_groups"]], [1, 2, 3, 4])

    def test_equal_points_rank_by_match_wins(self) -> None:
        """Syracuse 2026: 56 points each, 10 Match wins above 9."""
        t = self.tournament("trios", 12, group_matches=1)
        draw_sub_groups(t)
        t.lock_and_build()
        # A tied Match on Rounds and points: the node's winner decides.
        self._play(t.nodes.get(), (50, 50), (50, 50))
        rows = sub_group_standings(t)
        self.assertEqual([r.wins for r in rows], [1, 1, 0, 0])
        self.assertEqual([r.points for r in rows], [2, 2, 0, 0])


class PlayTests(_SubGroupCase):
    def test_both_formats_play_to_a_champion(self) -> None:
        for fmt in ("trios", "duos"):
            with self.subTest(fmt=fmt):
                t = self.tournament(fmt, 12, group_matches=3)
                draw_sub_groups(t)
                t.lock_and_build()
                total = t.nodes.count()
                with patch.object(BatchSimulator, "ROUND_TICKS", _FAST_TICKS):
                    result = self.ok(self.api.post(self.url(t, "play-next/")))
                    self.assertIsNone(result["champion_sub_group"])
                    played = 1
                    while play_next_node(t) is not None:
                        played += 1
                self.assertEqual(played, total)
                t.refresh_from_db()
                self.assertEqual(t.state, "completed")
                self.assertIsNotNone(t.champion_sub_group)
                states = PlayerRoundState.objects.filter(
                    game_round__match__series_match__node__tournament=t
                )
                roles: dict[int, Counter[str]] = defaultdict(Counter)
                for player_id, role in states.values_list("player_id", "role"):
                    roles[player_id][role] += 1
                self.assertEqual(len(roles), 12)
                for counts in roles.values():
                    self.assertEqual(sum(counts.values()), 6)
                    if fmt == "trios":
                        self.assertEqual(
                            counts,
                            {
                                "commander": 1,
                                "heavy": 1,
                                "scout": 2,
                                "medic": 1,
                                "ammo": 1,
                            },
                        )
