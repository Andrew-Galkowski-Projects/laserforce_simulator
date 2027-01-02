"""LIVE-01: a round stepped a tick at a time, with one slot played by a person."""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from typing import Any

from django.test import SimpleTestCase

from matches.live_round import CALL_TICKS, LiveRound, pack_map, unpack_map
from matches.sim_helpers.follow_rule import Chase
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.pathfinding import build_movement_adjacency
from matches.sim_helpers.role_constants import MAX_SHOTS
from matches.sim_helpers.score_calculator import simulated_mvp
from matches.simulation import BatchSimulator
from matches.simulation.entrypoints import _SIMULATION_STATS, _roster_from_snapshot

ROLES = ("commander", "heavy", "scout", "scout", "medic", "ammo")
SEED = 42


def _side(first_id: int) -> list[dict[str, Any]]:
    return [
        {
            "player_id": first_id + i,
            "name": f"{role} {first_id + i}",
            "role": role,
            "stats": dict.fromkeys(_SIMULATION_STATS, 50),
        }
        for i, role in enumerate(ROLES)
    ]


def _open_map(rows: int = 12, cols: int = 24, wall: bool = True) -> MapContext:
    """A walled hall, with one wall across the middle that leaves two gaps."""
    zones = [
        [int(0 < r < rows - 1 and 0 < c < cols - 1) for c in range(cols)]
        for r in range(rows)
    ]
    if wall:
        for r in range(3, rows - 3):
            zones[r][cols // 2] = 0
    from core.map_processing import compute_sight_lines

    sight = {k: frozenset(v) for k, v in compute_sight_lines({"zones": zones}).items()}
    return MapContext(
        adj=build_movement_adjacency(zones),
        spawn_cells={"red": (5, 2), "blue": (5, cols - 3)},
        zone_data=zones,
        sight_data=sight,
        base_sight_data={
            "red": frozenset({"5,2", "5,3"}),
            "blue": frozenset({f"5,{cols - 3}", f"5,{cols - 4}"}),
            "neutral_1": frozenset({"1,12"}),
        },
        cell_los_counts={k: len(v) for k, v in sight.items()},
        high_los_cells=[(2, 5), (2, 18)],
        strong_spots=[(6, 5), (6, 18)],
        wall_meta={},
        team_spawn_pools={
            "red": [(r, 2) for r in range(2, 9)],
            "blue": [(r, cols - 3) for r in range(2, 9)],
        },
    )


MAP = _open_map()


def _round(movement_ctx: MapContext = MAP, seed: int = SEED) -> LiveRound:
    return LiveRound(_side(1), _side(101), movement_ctx, seed)


def _player(live: LiveRound, tag_id: str) -> Any:
    return next(p for p in live.players if p.tag_id == tag_id)


def _alone(live: LiveRound, *tags: str) -> None:
    """Only *tags* are left in play, so nothing else decides the outcome."""
    for p in live.players:
        if p.tag_id not in tags:
            p.final_lives = 0
            p.was_eliminated_at = 0


def _put(player: Any, cell: tuple[int, int]) -> None:
    player.cell_row, player.cell_col = cell


class SteppedRoundTests(SimpleTestCase):
    def test_nobody_in_a_slot_plays_the_recorded_round(self) -> None:
        random.seed(SEED)
        events: list[dict[str, Any]] = []
        result, red, blue = BatchSimulator()._simulate_round(
            _roster_from_snapshot(_side(1)),
            _roster_from_snapshot(_side(101)),
            event_log=events,
            movement_ctx=MAP,
        )
        live = _round()
        live.run_to(1800)
        self.assertEqual(live._events, events)
        self.assertEqual(
            [(p.tag_id, p.cell_row, p.cell_col, p.final_lives) for p in live.players],
            [(p.tag_id, p.cell_row, p.cell_col, p.final_lives) for p in red + blue],
        )
        self.assertTrue(live.over)
        self.assertGreater(result["red_points"] + result["blue_points"], 0)

    def test_run_to_stops_at_the_tick_and_sends_no_old_events(self) -> None:
        live = _round()
        live.run_to(40)
        frame = live.frame()
        self.assertEqual((live.tick, frame["tick"], frame["events"]), (40, 40, []))
        self.assertFalse(frame["over"])

    def test_a_saved_moment_plays_on_the_same_every_time(self) -> None:
        live = _round()
        live.run_to(100)
        saved = live.save()
        live.run_to(300)
        for _ in range(2):
            again = LiveRound.load(saved)
            self.assertEqual(again.tick, 100)
            again.run_to(300)
            self.assertEqual(again._events, live._events)


class TakeOverTests(SimpleTestCase):
    def test_the_slot_keeps_what_it_had(self) -> None:
        live = _round()
        live.run_to(30)
        before = _player(live, "red_scout_1")
        had = (before.final_lives, before.final_shots, before.cell_row)
        me = live.take_over("red_scout_1")
        self.assertTrue(me.is_live)
        self.assertEqual((me.final_lives, me.final_shots, me.cell_row), had)

    def test_an_unknown_an_eliminated_or_a_second_player_is_refused(self) -> None:
        live = _round()
        _player(live, "red_heavy").final_lives = 0
        for tag in ("red_wizard", "red_heavy"):
            with self.assertRaises(ValueError):
                live.take_over(tag)
        live.take_over("red_medic")
        with self.assertRaises(ValueError):
            live.take_over("red_ammo")

    def test_every_role_plays_a_long_stretch_and_only_moves_when_told(self) -> None:
        for role in ("commander", "heavy", "scout_1", "medic", "ammo"):
            with self.subTest(role=role):
                live = _round()
                live.run_to(20)
                me = live.take_over(f"red_{role}")
                cell = (me.cell_row, me.cell_col)
                shots = me.counters.shots_missed + me.counters.tags_made
                for _ in range(300):
                    me.final_lives = max(me.final_lives, 5)
                    live.step({"special": True, "base": True})
                    if live.over:
                        break
                self.assertEqual((me.cell_row, me.cell_col), cell)
                self.assertEqual(
                    me.counters.shots_missed + me.counters.tags_made, shots
                )


class MvpTests(SimpleTestCase):
    """LIVE-05: the person's MVP score, once they have nothing left to play."""

    def test_it_comes_when_the_round_is_over(self) -> None:
        whole = _round()
        whole.run_to(1800)
        live = _round()
        live.run_to(whole.tick - 2)
        survivor = next(p for p in whole.players if p.final_lives > 0)
        player = live.take_over(survivor.tag_id)
        self.assertIsNone(live.frame()["mvp"])
        frame = live.step()
        while not live.over and player.final_lives > 0:
            frame = live.step()
        self.assertTrue(frame["over"])
        self.assertEqual(frame["mvp"], simulated_mvp(player, live._result))

    def test_it_comes_when_they_are_out_with_no_wipe_bonus(self) -> None:
        live = _round()
        live.run_to(30)
        scout = live.take_over("red_scout_1")
        scout.tags_by_target = {"blue_heavy": 4, "blue_commander": 1, "blue_medic": 9}
        scout.final_lives = 0
        self.assertFalse(live.over)
        self.assertEqual(live.frame()["mvp"], simulated_mvp(scout, live._result))
        without = simulated_mvp(scout, live._result)
        scout.tags_by_target = {}
        self.assertAlmostEqual(without - simulated_mvp(scout, live._result), 1.0)


class ActionTests(SimpleTestCase):
    def _duel(self, mine: str, theirs: str) -> tuple[LiveRound, Any, Any]:
        live = _round(_open_map(wall=False))
        _alone(live, mine, theirs)
        me, them = live.take_over(mine), _player(live, theirs)
        _put(me, (5, 5))
        _put(them, (5, 9))
        return live, me, them

    def test_the_walk_drops_cells_inside_walls(self) -> None:
        live, me, _ = self._duel("red_scout_1", "blue_scout_1")
        frame = live.step({"path": [[5, 6], [0, 0], [5, 7]]})
        row = next(p for p in frame["players"] if p["tag"] == "red_scout_1")
        self.assertEqual((me.cell_row, me.cell_col), (5, 7))
        self.assertEqual((row["cell"], row["path"]), ([5, 7], [[5, 6], [5, 7]]))

    def test_an_aimed_shot_always_hits(self) -> None:
        live, me, them = self._duel("red_scout_1", "blue_commander")
        them.survival = 1000
        frame = live.step({"shots": ["blue_commander"]})
        self.assertEqual((me.counters.tags_made, them.shields), (1, 2))
        self.assertIn("tag", [e["type"] for e in frame["events"]])

    def test_the_frame_says_who_a_shot_would_not_tag(self) -> None:
        """The Same-target rule (MECH-09): the person was the last to hit them."""
        live, me, them = self._duel("red_scout_1", "blue_scout_1")

        def barred(frame: dict[str, Any]) -> list[str]:
            return [p["tag"] for p in frame["players"] if p["barred"] == "last"]

        self.assertEqual(barred(live.frame()), [])
        self.assertEqual(
            barred(live.step({"shots": ["blue_scout_1"]})), ["blue_scout_1"]
        )
        me.last_tagged_id = "a base"
        self.assertEqual(barred(live.frame()), [])

    def test_the_frame_tells_a_chase_from_the_last_one_tagged(self) -> None:
        """LIVE-06: tagging someone else ends the one, never the other (Follow rule)."""
        live, me, them = self._duel("red_scout_1", "blue_scout_1")
        live.step({"shots": ["blue_scout_1"]})
        me._chases[them.tag_id] = Chase(trail_start=them._trail.start_tick, banned=True)
        me.last_tagged_id = "a base"
        row = next(p for p in live.frame()["players"] if p["tag"] == them.tag_id)
        self.assertEqual(row["barred"], "chased")

    def test_a_missed_shot_is_spent_except_as_ammo(self) -> None:
        for tag, spent in (("red_scout_1", 2), ("red_ammo", 0)):
            with self.subTest(tag=tag):
                live, me, _ = self._duel(tag, "blue_medic")
                shots = me.final_shots
                live.step({"shots": [None, None]})
                self.assertEqual(shots - me.final_shots, spent)
                self.assertEqual(me.counters.shots_missed, 2)

    def test_a_downed_player_fires_nothing(self) -> None:
        live, me, them = self._duel("red_scout_1", "blue_scout_1")
        me.last_downed_time = 0
        live.step({"shots": ["blue_scout_1", None]})
        self.assertEqual((me.counters.tags_made, me.counters.shots_missed), (0, 0))

    def test_a_held_lock_becomes_a_missile_and_letting_go_ends_it(self) -> None:
        live, me, them = self._duel("red_commander", "blue_medic")
        them.flexibility = 0
        kinds: list[str] = []
        for _ in range(4):
            _put(them, (5, 9))
            kinds += [e["type"] for e in live.step({"lock": "blue_medic"})["events"]]
        self.assertIn("missiled", kinds)
        live, me, them = self._duel("red_commander", "blue_medic")
        live.step({"lock": "blue_medic"})
        row = next(p for p in live.frame()["players"] if p["tag"] == "red_commander")
        self.assertEqual(row["locking"], "blue_medic")
        live.step({})
        self.assertEqual(live._run.ctx.missile_locks, {})

    def test_the_commander_special_is_a_nuke(self) -> None:
        live, me, them = self._duel("red_commander", "blue_heavy")
        me.final_special = 20
        frame = live.step({"special": True})
        row = next(p for p in frame["players"] if p["tag"] == "red_commander")
        self.assertIsNotNone(row["nuke"])
        self.assertEqual(me.final_special, 0)

    def test_a_medic_gives_lives_to_a_teammate_only(self) -> None:
        live = _round(_open_map(wall=False))
        _alone(live, "red_medic", "red_scout_1", "blue_scout_1")
        me = live.take_over("red_medic")
        scout, enemy = _player(live, "red_scout_1"), _player(live, "blue_scout_1")
        lives = (scout.final_lives, enemy.final_lives)
        live.step({"resupply": "red_scout_1"})
        self.assertEqual(scout.final_lives, lives[0] + 5)
        live.step({"resupply": "blue_scout_1"})
        self.assertLessEqual(enemy.final_lives, lives[1])
        self.assertEqual(me.counters.resupplies_given, 1)

    def test_a_base_is_captured_only_in_its_reach(self) -> None:
        live, me, them = self._duel("red_scout_1", "blue_medic")
        them.final_shots = 0  # or it Downs the Scout first
        self.assertIsNone(live.frame()["base"])
        live.step({"base": True})
        self.assertFalse(me.opposing_base_destroyed)
        _put(me, (5, 21))
        self.assertEqual(live.frame()["base"], 14)
        live.step({"base": True})
        self.assertTrue(me.opposing_base_destroyed)


class CallTests(SimpleTestCase):
    def _call(self, wall_side: tuple[int, int]) -> tuple[LiveRound, Any]:
        live = _round()
        _alone(live, "red_scout_1", "red_ammo", "blue_medic")
        me = live.take_over("red_scout_1")
        _put(me, wall_side)
        _put(_player(live, "red_ammo"), (5, 10))
        _put(_player(live, "blue_medic"), (10, 22))
        me.final_shots = 3
        return live, me

    def test_the_ammo_walks_round_the_wall_and_resupplies(self) -> None:
        live, me = self._call((5, 13))
        _player(live, "blue_medic").final_shots = 0  # it may not Tag them on the way
        self.assertEqual(live.step({"call": True})["called"], ["ammo"])
        for _ in range(CALL_TICKS):
            if live.step()["called"] == []:
                break
        self.assertGreaterEqual(me.final_shots, 13)

    def test_a_full_player_calls_nobody(self) -> None:
        live, me = self._call((5, 13))
        me.final_shots = MAX_SHOTS["scout"]
        self.assertEqual(live.step({"call": True})["called"], [])

    def test_a_call_nobody_answers_ends(self) -> None:
        live, me = self._call((5, 13))
        ammo = _player(live, "red_ammo")
        live.step({"call": True})
        for _ in range(CALL_TICKS + 1):
            ammo.last_downed_time = live.tick  # never Active, so never gives
            frame = live.step()
        self.assertEqual(frame["called"], [])


class SharedRoundTests(SimpleTestCase):
    """LIVE-08: several people in one round, on a server."""

    def _shared(
        self, *tags: str, wall: bool = False, only: bool = True
    ) -> tuple[LiveRound, list[Any]]:
        live = LiveRound(_side(1), _side(101), _open_map(wall=wall), SEED, shared=True)
        if only:
            _alone(live, *tags)
        return live, [live.take_over(tag) for tag in tags]

    @staticmethod
    def _row(frame: dict[str, Any], tag: str) -> dict[str, Any]:
        return next(p for p in frame["players"] if p["tag"] == tag)

    def test_each_person_plays_their_own_slot(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1")
        _put(red, (5, 5))
        _put(blue, (5, 9))
        live.play(
            {
                "red_scout_1": {"path": [[5, 6]], "shots": ["blue_scout_1"]},
                "blue_scout_1": {"path": [[6, 9]]},
            }
        )
        self.assertEqual((red.cell_row, red.cell_col), (5, 6))
        self.assertEqual((blue.cell_row, blue.cell_col), (6, 9))
        self.assertEqual((red.counters.tags_made, blue.counters.tags_made), (1, 0))
        barred = [
            self._row(live.frame(mine), theirs)["barred"]
            for mine, theirs in (
                ("red_scout_1", "blue_scout_1"),
                ("blue_scout_1", "red_scout_1"),
            )
        ]
        self.assertEqual(barred, ["last", None])

    def test_both_get_the_same_tag_and_someone_silent_stands_still(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1")
        _put(red, (5, 5))
        _put(blue, (5, 9))
        live.play({"red_scout_1": {"shots": ["blue_scout_1"]}})
        self.assertEqual((blue.cell_row, blue.cell_col), (5, 9))
        for tag in ("red_scout_1", "blue_scout_1"):
            kinds = [e["type"] for e in live.frame(tag)["events"]]
            self.assertIn("tag", kinds)

    def test_a_slot_has_one_person_and_can_be_given_back(self) -> None:
        live, (red, _) = self._shared("red_scout_1", "blue_scout_1", only=False)
        with self.assertRaises(ValueError):
            live.take_over("red_scout_1")
        cell = (red.cell_row, red.cell_col)
        for _ in range(20):
            live.play({})
        self.assertEqual((red.cell_row, red.cell_col), cell)
        live.give_back("red_scout_1")
        walked = set()
        for _ in range(40):
            live.play({})
            walked.add((red.cell_row, red.cell_col))
        self.assertGreater(len(walked), 1)  # it may be back where it began
        live.give_back("red_scout_1")  # twice is harmless
        self.assertIs(live.take_over("red_scout_1"), red)

    def test_nobody_outruns_a_sprint_or_walks_through_a_wall(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1", wall=True)
        _put(red, (5, 2))
        _put(blue, (5, 11))
        live.play(
            {
                "red_scout_1": {"path": [[5, c] for c in range(3, 23)]},
                "blue_scout_1": {"path": [[5, 13]]},  # over the wall at column 12
            }
        )
        self.assertEqual(red.cell_col, 5)  # 16 ft saved up, at 5 ft a square
        live.play({"red_scout_1": {"path": [[5, c] for c in range(6, 12)]}})
        self.assertEqual(red.cell_col, 6)  # then 8 ft a tick
        self.assertEqual((blue.cell_row, blue.cell_col), (5, 11))

    def test_a_square_skipped_at_a_corner_is_still_a_walk(self) -> None:
        live, (red, _) = self._shared("red_scout_1", "blue_scout_1", wall=True)
        _put(red, (3, 11))
        live.play({"red_scout_1": {"path": [[2, 12]]}})  # (3, 12) is the wall
        self.assertEqual((red.cell_row, red.cell_col), (2, 12))

    def test_a_shot_through_a_wall_is_a_miss(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1", wall=True)
        _put(red, (5, 11))
        _put(blue, (5, 13))
        live.play({"red_scout_1": {"shots": ["blue_scout_1"]}})
        self.assertEqual((red.counters.tags_made, red.counters.shots_missed), (0, 1))

    def test_two_people_on_one_square_see_and_tag_each_other(self) -> None:
        """A square is not in its own list of squares in sight."""
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1")
        _put(red, (5, 5))
        _put(blue, (5, 5))
        for _ in range(3):  # past the walks from where they started
            live.play({})
        frame = live.frame("red_scout_1")
        self.assertEqual(self._row(frame, "blue_scout_1")["cell"], [5, 5])
        live.play({"red_scout_1": {"shots": ["blue_scout_1"]}})
        self.assertEqual(red.counters.tags_made, 1)

    def test_a_shot_at_someone_who_just_turned_the_corner_counts(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1", wall=True)
        _put(red, (2, 5))
        _put(blue, (2, 13))
        live.play({})
        live.play({"blue_scout_1": {"path": [[3, 13], [4, 13], [5, 13], [6, 13]]}})
        self.assertFalse(live._map.can_see((2, 5), (6, 13)))
        live.play({"red_scout_1": {"shots": ["blue_scout_1"]}})
        self.assertEqual(red.counters.tags_made, 1)

    def test_a_burst_is_cut_to_what_a_phaser_fires(self) -> None:
        live, (red, _) = self._shared("red_scout_1", "blue_scout_1")
        for _ in range(4):
            live.play({"red_scout_1": {"shots": [None] * 50}})
        self.assertEqual(red.counters.shots_missed, 2 + 1 + 1 + 1)

    def test_the_frame_leaves_out_who_is_out_of_sight(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_heavy", wall=True)
        _put(red, (5, 6))
        _put(blue, (5, 20))
        live.play({})
        hidden = self._row(live.frame("red_scout_1"), "blue_heavy")
        self.assertEqual(
            (hidden["cell"], hidden["path"], hidden["lives"]), (None, [], 1)
        )
        self.assertEqual(
            self._row(live.frame("red_scout_1"), "red_scout_1")["cell"], [5, 6]
        )
        _put(blue, (2, 6))
        live.play({})
        shown = self._row(live.frame("red_scout_1"), "blue_heavy")
        self.assertEqual((shown["cell"], shown["lives"]), ([2, 6], blue.final_lives))
        # Never what the page does not show of someone else.
        self.assertEqual((shown["shots"], shown["missiles"], shown["sp"]), (0, 0, 0))

    def test_steps_behind_a_wall_are_heard_roughly(self) -> None:
        live, (red, blue) = self._shared("red_scout_1", "blue_scout_1", wall=True)
        _put(red, (5, 10))
        _put(blue, (5, 15))
        live.play({"blue_scout_1": {"path": [[5, 14]]}})
        frame = live.frame("red_scout_1")
        self.assertIsNone(self._row(frame, "blue_scout_1")["cell"])
        self.assertEqual([h["type"] for h in frame["heard"]], ["steps"])
        self.assertNotEqual(frame["heard"][0]["cell"], [5, 14])
        live.play({})
        self.assertEqual(live.frame("red_scout_1")["heard"], [])

    def test_a_round_that_is_not_shared_hides_nothing(self) -> None:
        live = _round()
        live.take_over("red_scout_1")
        frame = live.step()
        self.assertNotIn("heard", frame)
        self.assertTrue(all(p["cell"] for p in frame["players"]))


class PackedMapTests(SimpleTestCase):
    def test_a_map_survives_json(self) -> None:
        back = unpack_map(json.loads(json.dumps(pack_map(MAP))))
        names: list[Callable[[MapContext], Any]] = [
            lambda m: m.adj,
            lambda m: m.sight_data,
            lambda m: m.base_sight_data,
            lambda m: m.team_spawn_pools,
            lambda m: m.spawn_cells,
            lambda m: m.high_los_cells,
            lambda m: m.cell_los_counts,
        ]
        for read in names:
            self.assertEqual(read(back), read(MAP))

    def test_the_round_is_the_same_on_a_packed_map(self) -> None:
        packed = unpack_map(json.loads(json.dumps(pack_map(MAP))))
        # One after the other: both draw from the module-level RNG.
        first = _round()
        first.run_to(300)
        second = _round(packed)
        second.run_to(300)
        self.assertEqual(first._events, second._events)
