"""LIVE-08: a shared game (``game``) and the process that holds it (``server``)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from websockets.asyncio.client import ClientConnection, connect

from matches.live_round import pack_map
from matches.live_server import server as server_module
from matches.live_server import tickets
from matches.live_server.errors import GameError
from matches.live_server.game import Member, SharedGame
from matches.live_server.server import LiveServer, load_setup
from matches.live_server.tickets import make_ticket, read_ticket
from matches.shared_results import make_pass
from matches.tests.conftest import make_team_with_slots
from matches.tests.test_live_round import _open_map, _put, _side
from matches.tests.test_playback_map import _make_arena_map


def _setup() -> dict[str, Any]:
    sides = {"red": _side(1), "blue": _side(101)}
    return {
        "seed": None,
        **sides,
        "map": pack_map(_open_map(wall=False)),
        "bases": [],
        "team_red_name": "Comets",
        "team_blue_name": "Vipers",
        "arena_map_name": "Hall",
        "players": [
            {"id": p["player_id"], "name": p["name"], "team": side, "role": p["role"]}
            for side, roster in sides.items()
            for p in roster
        ],
    }


SETUP = _setup()


class SharedGameTests(SimpleTestCase):
    def setUp(self) -> None:
        self.game = SharedGame(SETUP, public=True, seed=7)
        self.ann = self.game.join("Ann")
        self.bob = self.game.join("Bob")

    def _start(self) -> None:
        self.game.pick(self.ann, "red_scout_1")
        self.game.pick(self.bob, "blue_scout_2")
        self.game.start(self.ann)

    def _player(self, member: Member) -> Any:
        return self.game._player(member)

    def test_the_slots_are_the_engines_own_tags(self) -> None:
        self._start()
        assert self.game.round is not None
        self.assertEqual(
            self.game.slots, {p.tag_id: p.player_id for p in self.game.round.players}
        )

    def test_the_first_one_hosts_and_only_the_host_starts(self) -> None:
        self.game.pick(self.bob, "red_medic")
        with self.assertRaisesMessage(GameError, "Only the host"):
            self.game.start(self.bob)
        self.game.start(self.ann)
        self.assertEqual(self.game.state, "playing")
        with self.assertRaisesMessage(GameError, "has started"):
            self.game.start(self.ann)

    def test_a_game_needs_someone_to_play_it(self) -> None:
        with self.assertRaisesMessage(GameError, "Nobody has picked"):
            self.game.start(self.ann)

    def test_two_people_cannot_have_one_player(self) -> None:
        self.game.pick(self.ann, "red_medic")
        with self.assertRaisesMessage(GameError, "Someone else"):
            self.game.pick(self.bob, "red_medic")
        with self.assertRaisesMessage(GameError, "no such player"):
            self.game.pick(self.bob, "red_wizard")
        self.game.pick(self.ann, None)
        self.game.pick(self.bob, "red_medic")
        self.assertEqual(self.bob.slot, "red_medic")

    def test_names_are_tidied_and_told_apart(self) -> None:
        names = [self.game.join(n).name for n in ("  Ann ", "", "x" * 99)]
        self.assertEqual(names, ["Ann 2", "Guest", "x" * 24])

    def test_only_the_last_who_left_are_remembered(self) -> None:
        left = [self.game.join("Cat")]
        for _ in range(40):
            self.game.leave(left[-1])
            left.append(self.game.join("Cat"))
        self.assertLess(len(self.game.members), 30)
        self.assertIsNone(self.game.come_back(left[0].key))
        self.assertIs(self.game.come_back(left[-2].key), left[-2])

    def test_a_full_game_takes_nobody_else(self) -> None:
        for _ in range(10):
            self.game.join("More")
        with self.assertRaisesMessage(GameError, "full"):
            self.game.join("One too many")

    def test_what_people_do_between_ticks_is_played_together(self) -> None:
        self._start()
        me = self._player(self.ann)
        _put(me, (5, 5))
        self.game.act(self.ann, 1, {"path": [[5, 6]]})
        self.game.act(self.ann, 2, {"path": [[5, 7]], "shots": [None]})
        told = self.game.tick()
        self.assertEqual((me.cell_row, me.cell_col), (5, 7))
        self.assertEqual(me.counters.shots_missed, 1)
        self.assertEqual((told[self.ann.id]["ack"], told[self.bob.id]["ack"]), (2, 0))
        self.game.tick()
        self.assertEqual(me.counters.shots_missed, 1)  # once, not every tick

    def test_people_see_each_other_move_between_ticks(self) -> None:
        self._start()
        _put(self._player(self.ann), (5, 5))
        _put(self._player(self.bob), (5, 9))
        self.game.move(self.bob, 9.8, 5.5, 3.1)
        moves = self.game.moves()
        self.assertEqual(
            moves[self.ann.id]["players"],
            [[self._player(self.bob).player_id, 9.8, 5.5, 3.1]],
        )
        self.assertNotIn(self.bob.id, moves)
        for far in (20.0, float("nan")):  # a page cannot put itself anywhere
            self.game.move(self.bob, far, 5.5, 0)
        self.assertEqual(self.bob.spot, (9.8, 5.5, 3.1))

    def test_the_simulator_takes_over_for_who_leaves_until_they_are_back(self) -> None:
        self._start()
        player = self._player(self.ann)
        self.game.leave(self.ann)
        self.assertFalse(player.is_live)
        self.assertEqual(self.game.host, self.bob.id)
        self.assertNotIn(self.ann.id, self.game.tick())
        self.assertIs(self.game.come_back(self.ann.key), self.ann)
        self.assertTrue(player.is_live)
        self.assertIsNone(self.game.come_back("not a key"))

    def test_someone_can_drop_in_to_a_running_game(self) -> None:
        self._start()
        for _ in range(5):
            self.game.tick()
        cat = self.game.join("Cat")
        self.assertEqual(self.game.frame(cat)["t"], "watch")
        self.game.pick(cat, "blue_medic")
        self.assertEqual(self.game.frame(cat)["t"], "frame")
        self.game._player(cat).final_lives = 0
        self.game.pick(cat, "blue_ammo")
        with self.assertRaisesMessage(GameError, "is out"):
            self.game.pick(cat, "blue_medic")
        self.assertEqual(cat.slot, "blue_ammo")

    def test_the_same_people_can_play_another_one(self) -> None:
        self._start()
        with self.assertRaisesMessage(GameError, "not over"):
            self.game.again(self.ann, 8)
        assert self.game.round is not None
        self.game.round.over = True
        with self.assertRaisesMessage(GameError, "Only the host"):
            self.game.again(self.bob, 8)
        self.game.again(self.ann, 8)
        self.assertEqual((self.game.state, self.ann.slot), ("lobby", "red_scout_1"))
        self.game.start(self.ann)
        self.assertEqual(self.game.round.tick, 0)

    def test_each_game_rolls_its_own_dice(self) -> None:
        def play(games: list[SharedGame]) -> list[Any]:
            for game in games:
                member = game.join("Ann")
                game.pick(member, "red_ammo")
                game.start(member)
            for _ in range(60):
                for game in games:
                    game.tick()
            assert games[0].round is not None
            return games[0].round._events

        alone = play([SharedGame(SETUP, public=True, seed=9)])
        beside = play([SharedGame(SETUP, public=True, seed=s) for s in (9, 10)])
        self.assertEqual(alone, beside)

    def test_nobody_is_sent_the_stats(self) -> None:
        about = json.dumps(self.game.about())
        self.assertNotIn("stats", about)
        self.assertEqual(self.game.about()["map"].keys(), {"zones", "feet_per_square"})


class SharedGameRecordTests(SimpleTestCase):
    """LIVE-09: what is kept of a game."""

    def setUp(self) -> None:
        self.game = SharedGame(SETUP, public=True, seed=7)
        self.ann = self.game.join("Ann", {"account": 5})
        self.bob = self.game.join("Bob", {"guest": "b"})
        self.cat = self.game.join("Cat")
        self.game.pick(self.ann, "red_scout_1")
        self.game.pick(self.bob, "blue_scout_1")
        self.game.pick(self.cat, "red_medic")
        self.game.start(self.ann)

    def _play(self, ticks: int, member: Member, tags: int = 0) -> None:
        for _ in range(ticks):
            self.game.tick()
        counters = self.game._player(member).counters
        counters.tags_made += tags
        counters.points_scored += 100 * tags

    def _results(self) -> dict[tuple[str, str], dict[str, Any]]:
        return {
            (r["name"], f"{r['side']} {r['role']}"): r
            for r in self.game.record()["results"]
        }

    def test_each_known_person_has_a_result(self) -> None:
        self._play(10, self.ann, tags=3)
        results = self._results()
        self.assertEqual(set(results), {("Ann", "red scout"), ("Bob", "blue scout")})
        mine = results["Ann", "red scout"]
        self.assertEqual((mine["owner"], mine["seconds"]), ({"account": 5}, 5))
        self.assertGreaterEqual(mine["tags"], 3)

    def test_what_the_simulator_did_in_the_slot_is_not_theirs(self) -> None:
        self._play(4, self.bob, tags=1)
        mine = self._results()["Bob", "blue scout"]["tags"]
        self.game.leave(self.bob)
        assert self.game.round is not None
        player = next(p for p in self.game.round.players if p.tag_id == "blue_scout_1")
        player.counters.tags_made += 50
        self.game.come_back(self.bob.key)
        self._play(4, self.bob, tags=2)
        result = self._results()["Bob", "blue scout"]
        self.assertLess(result["tags"], 50)
        self.assertGreaterEqual(result["tags"], mine + 2)
        self.assertEqual(result["seconds"], 4)

    def test_two_players_are_two_results(self) -> None:
        self._play(4, self.ann, tags=1)
        self.game.pick(self.ann, "red_heavy")
        self._play(4, self.ann)
        self.assertLessEqual(
            {("Ann", "red scout"), ("Ann", "red heavy")}, set(self._results())
        )

    def test_the_game_has_its_names_and_score(self) -> None:
        self._play(2, self.ann, tags=2)
        game = self.game.record()["game"]
        self.assertEqual(
            (game["team_red_name"], game["arena_map_name"], game["finished"]),
            ("Comets", "Hall", False),
        )
        self.assertGreaterEqual(game["red_points"], 200)


class LiveServerTests(SimpleTestCase):
    """Real sockets on this machine, with a fast clock."""

    def _run(self, story: Callable[[LiveServer, str], Awaitable[None]]) -> None:
        async def run() -> None:
            self.saved: list[Any] = []
            live = LiveServer(load=lambda ticket: SETUP, save=self.saved.append)
            server = await live.listen("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                await asyncio.wait_for(story(live, f"ws://127.0.0.1:{port}"), 20)
            finally:
                server.close()
                await server.wait_closed()

        with patch.object(server_module, "TICK_SECONDS", 0.02):
            asyncio.run(run())

    @staticmethod
    async def _say(line: ClientConnection, kind: str, **rest: Any) -> None:
        await line.send(json.dumps({"t": kind, **rest}))

    @staticmethod
    async def _hear(line: ClientConnection, kind: str) -> dict[str, Any]:
        while True:
            message = json.loads(await line.recv())
            if message["t"] == kind:
                return message

    async def _host(self, line: ClientConnection, public: bool = True) -> str:
        ticket = make_ticket(1, 2, 3, public)
        mine = make_pass({"account": 1})
        await self._say(line, "host", ticket=ticket, name="Ann", **{"pass": mine})
        return (await self._hear(line, "welcome"))["code"]

    def test_two_people_play_one_game(self) -> None:
        async def story(live: LiveServer, url: str) -> None:
            async with connect(url) as ann, connect(url) as bob:
                code = await self._host(ann)
                await self._say(bob, "join", code=code.lower(), name="Bob")
                await self._hear(bob, "welcome")
                await self._say(ann, "pick", slot="red_scout_1")
                await self._say(bob, "pick", slot="blue_scout_1")
                while None in [
                    m["slot"] for m in (await self._hear(ann, "lobby"))["members"]
                ]:
                    pass
                await self._say(ann, "start")
                await self._say(bob, "act", n=4, action={"shots": [None]})
                while (await self._hear(bob, "frame"))["ack"] != 4:
                    pass
                first = await self._hear(ann, "frame")
                later = await self._hear(ann, "frame")
                self.assertGreater(later["frame"]["tick"], first["frame"]["tick"])

        self._run(story)

    def test_the_game_goes_on_without_who_left_and_ends_when_all_did(self) -> None:
        async def story(live: LiveServer, url: str) -> None:
            async with connect(url) as ann:
                async with connect(url) as bob:
                    code = await self._host(ann)
                    await self._say(bob, "join", code=code, name="Bob")
                    await self._hear(bob, "welcome")
                    await self._say(ann, "pick", slot="red_scout_1")
                    await self._say(ann, "start")
                    await self._hear(bob, "watch")
                while len((await self._hear(ann, "lobby"))["members"]) > 1:
                    pass
                while not (await self._hear(ann, "frame"))["frame"]["tick"]:
                    pass
            self.assertIn(code, live.tables)
            with patch.object(server_module, "EMPTY_SECONDS", -1):
                while live.tables or not self.saved:
                    await asyncio.sleep(0.01)
            [record] = self.saved
            self.assertFalse(record["game"]["finished"])
            self.assertEqual([r["name"] for r in record["results"]], ["Ann"])

        self._run(story)

    def test_only_public_games_are_listed(self) -> None:
        async def story(live: LiveServer, url: str) -> None:
            async with connect(url) as ann, connect(url) as bob, connect(url) as cat:
                shown = await self._host(ann)
                await self._host(bob, public=False)
                await self._say(cat, "list")
                games = (await self._hear(cat, "list"))["games"]
                self.assertEqual([g["code"] for g in games], [shown])
                self.assertEqual((games[0]["host"], games[0]["people"]), ("Ann", 1))

        self._run(story)

    def test_nonsense_gets_an_answer_and_harms_nobody(self) -> None:
        async def story(live: LiveServer, url: str) -> None:
            async with connect(url) as line:
                for raw in (
                    "{",
                    "[]",
                    "7",
                    '{"t":"join"}',
                    '{"t":"host","ticket":"x"}',
                ):
                    await line.send(raw)
                    await self._hear(line, "error")
                await self._say(line, "join", code="NOSUCH", name="Bob")
                heard = await self._hear(line, "error")
                self.assertIn("no game with that code", heard["message"])
                await self._host(line)
                await self._say(line, "pick", slot="red_medic")
                await self._say(line, "start")
                for action in ({"path": "x"}, {"path": [1]}, {"path": [["a", "b"]]}):
                    await self._say(line, "act", n=1, action=action)
                    await self._hear(line, "error")
                await self._say(line, "at", x="nan", y=1, h=1)
                tick = (await self._hear(line, "frame"))["frame"]["tick"]
                self.assertGreater(
                    (await self._hear(line, "frame"))["frame"]["tick"], tick
                )

        self._run(story)

    def test_who_comes_back_with_their_key_has_their_slot_again(self) -> None:
        async def story(live: LiveServer, url: str) -> None:
            async with connect(url) as ann, connect(url) as bob:
                code = await self._host(ann)
                await self._say(bob, "join", code=code, name="Bob")
                key = (await self._hear(bob, "welcome"))["key"]
                await self._say(bob, "pick", slot="blue_heavy")
                await self._hear(bob, "lobby")
                await bob.close()
                async with connect(url) as again:
                    await self._say(again, "join", code=code, key=key)
                    lobby = await self._hear(again, "lobby")
                    self.assertIn(
                        ("Bob", "blue_heavy"),
                        [(m["name"], m["slot"]) for m in lobby["members"]],
                    )

        self._run(story)


class TicketTests(TestCase):
    def test_a_ticket_names_a_setup_the_server_can_load(self) -> None:
        red, _ = make_team_with_slots("TkR")
        blue, _ = make_team_with_slots("TkB")
        arena_map, _ = _make_arena_map("TkArena")
        ticket = read_ticket(make_ticket(red.pk, blue.pk, arena_map.pk, True))
        self.assertTrue(ticket["public"])
        self.assertEqual(load_setup(ticket)["team_red_name"], red.name)
        with self.assertRaisesMessage(GameError, "is gone"):
            load_setup({**ticket, "map": 999999})
        with self.assertRaisesMessage(GameError, "itself"):
            load_setup({**ticket, "blue": red.pk})

    def test_a_forged_or_old_ticket_is_refused(self) -> None:
        with self.assertRaises(GameError):
            read_ticket("made up")
        ticket = make_ticket(1, 2, 3, False)
        with patch.object(tickets, "_TICKET_SECONDS", -1):
            with self.assertRaisesMessage(GameError, "expired"):
                read_ticket(ticket)
