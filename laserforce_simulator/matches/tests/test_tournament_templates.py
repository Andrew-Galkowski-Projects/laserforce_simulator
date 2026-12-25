"""LG-02x-3 — Tournaments modelled on past real events: the shipped templates
file, creating one, and ``/api/tournaments/templates/`` + ``from-template/``."""

from __future__ import annotations

from django.test import SimpleTestCase

from matches.group_play import GROUP_SIZES, even_match_count
from matches.models import Tournament
from matches.tests.league_api_fixtures import LeagueApiTestCase
from matches.tournament_services.create import TournamentCreateForm
from matches.tournament_services.templates import create_tournament_from_template
from matches.tournament_templates import SLOTS, tournament_templates
from teams.models import ROLE_CHOICES, Player, Team

TEMPLATES_URL = "/api/tournaments/templates/"
FROM_TEMPLATE_URL = "/api/tournaments/from-template/"


class ShippedTemplatesTests(SimpleTestCase):
    def test_every_team_can_field_a_full_roster(self) -> None:
        roles = {role for role, _ in ROLE_CHOICES}
        for template in tournament_templates():
            if template.group_matches:
                continue
            self.assertGreaterEqual(len(template.teams), 4, template.key)
            names = [team.name for team in template.teams]
            self.assertEqual(len(names), len(set(names)), template.key)
            for team in template.teams:
                with self.subTest(template=template.key, team=team.name):
                    slots = [p.slot for p in team.players if p.slot]
                    self.assertEqual(slots, list(SLOTS))
                    players = [p.name for p in team.players]
                    self.assertEqual(len(players), len(set(players)))
                    for player in team.players:
                        self.assertTrue(player.name)
                        self.assertTrue(0 <= player.rating <= 100)
                        self.assertTrue(set(player.preferred_roles) <= roles)

    def test_trios_and_duos_have_whole_groups_and_an_even_schedule(self) -> None:
        events = {t.format: t for t in tournament_templates() if t.group_matches}
        self.assertEqual(set(events), set(GROUP_SIZES))
        for fmt, template in events.items():
            size = GROUP_SIZES[fmt]
            self.assertEqual({len(team.players) for team in template.teams}, {size})
            self.assertEqual(
                even_match_count(len(template.teams), size, template.group_matches),
                template.group_matches,
            )

    def test_formats_are_ones_the_create_form_offers(self) -> None:
        fields = TournamentCreateForm.base_fields
        for template in tournament_templates():
            for name in ("format", "rr_legs", "split_pool", "rrde_combo"):
                value = getattr(template, name)
                if value == "":
                    continue
                with self.subTest(template=template.key, field=name):
                    self.assertTrue(fields[name].valid_value(value))

    def test_newest_first_with_unique_keys(self) -> None:
        templates = tournament_templates()
        years = [t.year for t in templates]
        self.assertEqual(years, sorted(years, reverse=True))
        self.assertEqual(len({t.key for t in templates}), len(templates))

    def test_description_says_how_the_event_ran(self) -> None:
        by_key = {t.key: t.description for t in tournament_templates()}
        self.assertEqual(
            by_key["internationals_2026"],
            "10 teams: single round robin, then a split pool (top half / bottom half), "
            "then double elimination for every team.",
        )
        self.assertEqual(
            by_key["internationals_2019"],
            "10 teams: single round robin, then a split pool (odd ranks / even ranks), "
            "then double elimination for the top 8.",
        )
        self.assertEqual(
            by_key["nationals_2012"], "6 teams: triple round robin, no finals."
        )
        self.assertEqual(
            by_key["syracuse_trios_2026"],
            "9 trios with rotating partners, 12 matches each, no finals.",
        )


class TournamentTemplateApiTests(LeagueApiTestCase):
    def _create(self, key: str = "internationals_2015") -> dict:
        return self.ok(
            self.api.post(FROM_TEMPLATE_URL, {"template": key}, format="json"), 201
        )

    def test_list(self) -> None:
        rows = self.ok(self.api.get(TEMPLATES_URL))
        self.assertEqual(len(rows), len(tournament_templates()))
        self.assertEqual(
            set(rows[0]), {"key", "name", "year", "host", "description", "team_names"}
        )
        self.assertEqual(len(rows[0]["team_names"]), 9)

    def test_create_returns_the_detail_of_a_ready_tournament(self) -> None:
        data = self._create()
        self.assertEqual(data["name"], "Internationals 2015")
        self.assertEqual(data["state"], "setup")
        self.assertEqual(data["format"], "round_robin_double_elim")
        self.assertEqual((data["rr_legs"], data["split_pool"]), (1, ""))
        self.assertEqual((data["wb_advancers"], data["lb_advancers"]), (0, 0))
        self.assertEqual(data["manager"], self.user_a.id)
        self.assertEqual(
            sorted(p["seed"] for p in data["participants"]), list(range(1, 11))
        )
        locked = self.ok(self.api.post(f"/api/tournaments/{data['id']}/lock/"))
        self.assertEqual(locked["state"], "active")
        self.assertTrue(locked["can_play"])

    def test_a_trios_event_is_ready_to_lock(self) -> None:
        data = self._create("syracuse_trios_2026")
        self.assertEqual((data["format"], data["group_matches"]), ("trios", 12))
        self.assertEqual((data["pool_size"], data["participants"]), (27, []))
        groups = {
            row["sub_group"]["name"]: {p["player"]["name"] for p in row["players"]}
            for row in data["sub_groups"]
        }
        self.assertEqual(len(groups), 9)
        self.assertEqual(
            groups["Fireball Friends"], {"Beanz", "Death Knight", "Evol hate on me"}
        )
        self.assertFalse(any(row["is_drawn"] for row in data["sub_groups"]))
        locked = self.ok(self.api.post(f"/api/tournaments/{data['id']}/lock/"))
        nodes = [n for r in locked["brackets"][0]["rounds"] for n in r["nodes"]]
        self.assertEqual(len(nodes), 27)

    def test_teams_carry_the_real_roster(self) -> None:
        data = self._create()
        template = {t.key: t for t in tournament_templates()}["internationals_2015"]
        real = {team.name: team for team in template.teams}
        for entry in data["participants"]:
            team = Team.objects.get(pk=entry["team"]["id"])
            self.assertEqual(team.manager, self.user_a)
            self.assertTrue(team.is_valid_roster)
            players = real[team.name].players
            self.assertEqual(
                set(team.players.values_list("name", flat=True)),
                {p.name for p in players},
            )
            self.assertEqual(team.slot_commander.name, players[0].name)
            self.assertEqual(
                team.slot_commander.preferred_roles, players[0].preferred_roles
            )
            # Nothing personal is invented for a real person.
            self.assertIsNone(team.slot_commander.age)
            self.assertEqual(team.slot_commander.home_site, "")

    def test_a_stronger_real_player_gets_better_stats(self) -> None:
        self._create()
        ratings = {
            p.name: p.rating
            for t in tournament_templates()
            if t.key == "internationals_2015"
            for team in t.teams
            for p in team.players
        }
        for player in Player.objects.all():
            self.assertAlmostEqual(
                player.overall_rating, ratings[player.name], delta=10
            )

    def test_taken_team_names_get_the_year_then_a_number(self) -> None:
        first, second, third = (self._create() for _ in range(3))
        names = [
            {p["team"]["name"] for p in data["participants"]}
            for data in (first, second, third)
        ]
        self.assertIn("San Marcos", names[0])
        self.assertIn("San Marcos 2015", names[1])
        self.assertIn("San Marcos #2", names[2])

    def test_every_template_creates(self) -> None:
        for template in tournament_templates():
            with self.subTest(template=template.key):
                tournament = create_tournament_from_template(template, user=self.user_a)
                field = (
                    tournament.sub_groups
                    if template.group_matches
                    else tournament.participants
                )
                self.assertEqual(field.count(), len(template.teams))

    def test_unknown_or_missing_template_is_a_field_error(self) -> None:
        for body, code in (
            ({"template": "nationals_1999"}, "invalid_choice"),
            ({}, "required"),
        ):
            with self.subTest(body=body):
                self.error(
                    self.api.post(FROM_TEMPLATE_URL, body, format="json"),
                    400,
                    code,
                    field="template",
                )
        self.assertFalse(Tournament.objects.exists())

    def test_anonymous_is_401(self) -> None:
        self.error(self.anon.get(TEMPLATES_URL), 401, "not_authenticated")
        self.error(
            self.anon.post(FROM_TEMPLATE_URL, {}, format="json"),
            401,
            "not_authenticated",
        )
