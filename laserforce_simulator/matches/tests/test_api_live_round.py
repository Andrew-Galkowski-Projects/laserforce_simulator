"""LIVE-03: ``GET /api/rounds/<id>/live/`` and ``/api/rounds/live-engine/``."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from django.test import SimpleTestCase

from laserforce_simulator.testing import assert_owner_only
from matches.live_bundle import simulator_files
from matches.live_round import LiveRound, pack_map, unpack_map
from matches.live_server.tickets import read_ticket
from matches.models import GameRound
from matches.tests.conftest import make_team_with_slots
from matches.tests.test_api_round_playback import _PlaybackApiCase
from matches.tests.test_live_round import MAP, SEED, _side
from matches.tests.test_playback_map import _make_arena_map

#: Plays 60 ticks from the files alone, and prints what happened.
_PLAY = """
import json, sys
sys.path.insert(0, sys.argv[1])
from matches.live_round import LiveRound, unpack_map
data = json.load(sys.stdin)
live = LiveRound(data["red"], data["blue"], unpack_map(data["map"]), int(data["seed"]))
live.run_to(60)
live.take_over("red_scout_1")
live.step({"shots": [None], "call": True})
print(json.dumps({"events": live._events, "loaded": sorted(sys.modules)}))
"""


class SimulatorFilesTests(SimpleTestCase):
    def test_the_files_play_the_same_round_with_no_packages_installed(self) -> None:
        body: dict[str, Any] = {
            "red": _side(1),
            "blue": _side(101),
            "map": pack_map(MAP),
        }
        with tempfile.TemporaryDirectory() as root:
            for name, source in simulator_files().items():
                path = Path(root, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            # -I -S: no site-packages, as in the browser, so no Django and no numpy.
            done = subprocess.run(
                [sys.executable, "-I", "-S", "-c", _PLAY, root],
                input=json.dumps({**body, "seed": str(SEED)}),
                capture_output=True,
                text=True,
                timeout=60,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        played = json.loads(done.stdout)
        self.assertNotIn("numpy", played["loaded"])

        packed = unpack_map(json.loads(json.dumps(body["map"])))
        here = LiveRound(body["red"], body["blue"], packed, SEED)
        here.run_to(60)
        here.take_over("red_scout_1")
        here.step({"shots": [None], "call": True})
        self.assertEqual(played["events"], json.loads(json.dumps(here._events)))


class LiveApiTests(_PlaybackApiCase):
    def simulated(self, **changes: Any) -> GameRound:
        arena_map, _ = _make_arena_map("LiveArena")
        game_round = self.make_round(
            arena_map=arena_map,
            rng_seed=2**62 + 1,
            roster_snapshot_json={"red": _side(1), "blue": _side(101)},
        )
        for name, value in changes.items():
            setattr(game_round, name, value)
        game_round.save()
        return game_round

    def test_it_sends_the_round_to_play(self) -> None:
        response = self.api.get(f"/api/rounds/{self.simulated().pk}/live/")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["seed"], str(2**62 + 1))
        self.assertEqual(len(data["red"]), 6)
        self.assertEqual(data["map"]["zones"], [[1] * 4] * 4)
        self.assertEqual(
            data["bases"],
            [{"type": "blue", "x": 3.5, "y": 3.5}, {"type": "red", "x": 0.5, "y": 0.5}],
        )
        LiveRound(data["red"], data["blue"], unpack_map(data["map"]), int(data["seed"]))

    def test_a_round_with_nothing_to_replay_is_a_400_with_the_reason(self) -> None:
        for changes, words in (
            ({"is_simulated": False}, "simulated"),
            ({"rng_seed": None}, "too old"),
            ({"roster_snapshot_json": None}, "too old"),
            ({"arena_map": None}, "no map"),
        ):
            with self.subTest(**changes):
                game_round = self.simulated(**changes)
                response = self.api.get(f"/api/rounds/{game_round.pk}/live/")
                self.assertEqual(response.status_code, 400)
                self.assertIn(words, response.json()["errors"][0]["message"])
                game_round.delete()

    def test_only_its_owner_can_play_it(self) -> None:
        game_round = self.simulated(manager=self.user_a)
        url = f"/api/rounds/{game_round.pk}/live/"
        assert_owner_only(url, owner=self.user_a, other=self.user_b)

    def test_the_engine_needs_a_sign_in(self) -> None:
        data = self.api.get("/api/rounds/live-engine/").json()["data"]
        self.assertIn("matches/live_round.py", data["files"])
        self.assertNotIn("matches/sim_helpers/pdf_report.py", data["files"])
        self.api.logout()
        self.assertEqual(self.api.get("/api/rounds/live-engine/").status_code, 401)


class NewGameApiTests(_PlaybackApiCase):
    """LIVE-07: ``GET /api/rounds/new-game/``, a game with no saved Round behind it."""

    def setUp(self) -> None:
        super().setUp()
        self.red, self.red_players = make_team_with_slots("NewR")
        self.blue, _ = make_team_with_slots("NewB")
        self.arena_map, _ = _make_arena_map("NewArena")

    def ask(self, **changes: Any) -> Any:
        params = {
            "team_red": self.red.pk,
            "team_blue": self.blue.pk,
            "arena_map": self.arena_map.pk,
            **changes,
        }
        return self.api.get("/api/rounds/new-game/", params)

    def errors(self, **changes: Any) -> list[tuple[str | None, str]]:
        response = self.ask(**changes)
        self.assertEqual(response.status_code, 400, response.content)
        return [(e["field"], e["message"]) for e in response.json()["errors"]]

    def test_it_sends_two_teams_a_map_and_everyone_to_pick_from(self) -> None:
        response = self.ask()
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(
            (data["team_red_name"], data["team_blue_name"], data["arena_map_name"]),
            (self.red.name, self.blue.name, "NewArena"),
        )
        self.assertEqual(len(data["players"]), 12)
        first = data["players"][0]
        self.assertEqual(
            (first["id"], first["team"], first["role"], first["start_lives"]),
            (self.red.slot_commander_id, "red", "commander", 15),
        )
        self.assertEqual((first["max_lives"], first["max_missiles"]), (30, 5))
        self.assertIsNone(data["players"][1]["special_cost"])  # a Heavy

    def test_a_person_can_play_it_from_the_first_tick(self) -> None:
        data = self.ask().json()["data"]
        live = LiveRound(data["red"], data["blue"], unpack_map(data["map"]), 5)
        live.take_over("red_medic")
        frame = live.step({"path": []})
        self.assertEqual(frame["tick"], 1)
        self.assertEqual(
            [p["id"] for p in frame["players"]], [p["id"] for p in data["players"]]
        )
        lives = [p["lives"] for p in LiveRound.frame(live)["players"]]
        self.assertEqual(lives, [p["start_lives"] for p in data["players"]])

    def test_it_leaves_the_seed_to_the_browser_and_saves_nothing(self) -> None:
        self.assertIsNone(self.ask().json()["data"]["seed"])
        self.assertFalse(GameRound.objects.exists())

    def test_a_setup_that_cannot_be_played_says_why(self) -> None:
        self.assertEqual(self.errors(arena_map="")[0][0], "arena_map")
        self.assertEqual(self.errors(team_red=999999)[0][0], "team_red")
        self.assertIn("itself", self.errors(team_blue=self.red.pk)[0][1])

    def test_one_player_cannot_be_on_both_sides(self) -> None:
        self.blue.slot_medic = self.red.slot_medic
        self.blue.save()
        self.assertTrue(self.errors())

    def test_another_accounts_team_is_not_offered(self) -> None:
        self.red.manager = self.user_b
        self.red.save()
        self.assertEqual(self.errors()[0][0], "team_red")

    def test_it_needs_a_sign_in(self) -> None:
        self.api.logout()
        self.assertEqual(self.ask().status_code, 401)


class SharedTicketApiTests(NewGameApiTests):
    """LIVE-08: ``POST /api/rounds/shared-ticket/`` refuses what a new game refuses."""

    def ask(self, **changes: Any) -> Any:
        setup = {
            "team_red": self.red.pk,
            "team_blue": self.blue.pk,
            "arena_map": self.arena_map.pk,
            **changes,
        }
        return self.api.post("/api/rounds/shared-ticket/", setup, format="json")

    def test_it_sends_two_teams_a_map_and_everyone_to_pick_from(self) -> None:
        ticket = read_ticket(self.ask(public=True).json()["data"]["ticket"])
        self.assertEqual(
            ticket,
            {
                "red": self.red.pk,
                "blue": self.blue.pk,
                "map": self.arena_map.pk,
                "public": True,
            },
        )
        ticket = read_ticket(self.ask().json()["data"]["ticket"])
        self.assertFalse(ticket["public"])

    # The game server tests these when it loads the ticket.
    test_a_person_can_play_it_from_the_first_tick = None  # type: ignore[assignment]
    test_one_player_cannot_be_on_both_sides = None  # type: ignore[assignment]
    test_it_leaves_the_seed_to_the_browser_and_saves_nothing = None  # type: ignore[assignment]
