"""``round_probe``: how players move, choose goals and use Actions over seeded rounds."""

from __future__ import annotations

import math
import random
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

from core.models import ArenaMap
from matches.lfstats_calibration import load_map_fixture
from matches.management.commands.round_probe import calibration_lineups, format_result
from matches.round_probe import (
    Measure,
    ProbeResult,
    _default_roster,
    _goal_source,
    _squares_to_target,
    goal_sharing_share,
    probe_seeds,
    run_probe,
)
from matches.sim_helpers import (
    base_run,
    board_flip,
    resupply_visit,
    shot,
    support_survival,
)
from matches.sim_helpers.base_run import BaseRun
from matches.sim_helpers.board_flip import Flip
from matches.sim_helpers.combat import cancel_missile_lock
from matches.sim_helpers.event_log import EventLog
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.map_loader import load_map_context
from matches.sim_helpers.resupply_visit import VisitEnd
from matches.sim_helpers.modes import Mode
from matches.sim_helpers.round_context import RoundContext
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.shot import ShotOutcome
from matches.sim_helpers.time_constants import SURVIVED_SENTINEL
from matches.simulation import BatchSimulator, entrypoints
from matches.tests.test_support_survival import _grid_map, _player, _sight
from teams.models import Player, Team

_SYRACUSE = Path(__file__).resolve().parents[3] / "data/maps/syracuse.json"
_ROLES = {"ammo", "commander", "heavy", "medic", "scout"}


class TestGoalSharingShare(SimpleTestCase):
    def test_the_share_of_team_ticks_where_two_teammates_share_a_goal(self) -> None:
        goals = {
            (1, "red"): {"a": (1, 1), "b": (1, 1), "c": (2, 2)},
            (1, "blue"): {"a": (1, 1), "b": (2, 2)},
            (2, "red"): {"a": (3, 3)},
            (2, "blue"): {"a": (4, 4), "b": (4, 4)},
        }
        self.assertEqual(goal_sharing_share(goals), 0.5)

    def test_no_goals_is_zero(self) -> None:
        self.assertEqual(goal_sharing_share({}), 0.0)


def _placed(role: str, team: str, row: int | None, col: int | None) -> SimpleNamespace:
    return SimpleNamespace(role=role, team_color=team, cell_row=row, cell_col=col)


class TestSquaresToTarget(SimpleTestCase):
    def test_an_attacker_measures_to_the_nearest_enemy_medic_or_ammo(self) -> None:
        commander = _placed("commander", "red", 0, 0)
        others = [
            _placed("medic", "red", 0, 1),  # own team: not a target
            _placed("heavy", "blue", 0, 2),  # not a target Role
            _placed("ammo", "blue", 0, 9),
            _placed("medic", "blue", 3, 4),
        ]
        self.assertEqual(_squares_to_target(commander, others), 7)

    def test_a_support_measures_to_its_own_heavy(self) -> None:
        medic = _placed("medic", "red", 0, 0)
        others = [_placed("heavy", "blue", 0, 1), _placed("heavy", "red", 2, 3)]
        self.assertEqual(_squares_to_target(medic, others), 5)

    def test_an_unplaced_target_is_skipped(self) -> None:
        medic = _placed("medic", "red", 0, 0)
        self.assertIsNone(
            _squares_to_target(medic, [_placed("heavy", "red", None, None)])
        )


class TestGoalSource(SimpleTestCase):
    def test_no_commitment_is_an_override(self) -> None:
        player = SimpleNamespace(_committed_goal=None)
        self.assertEqual(_goal_source(player, (1, 1)), "override")

    def test_a_goal_other_than_the_commitment_is_an_override(self) -> None:
        player = SimpleNamespace(_committed_goal=((2, 2), False, 10))
        self.assertEqual(_goal_source(player, (1, 1)), "override")

    def test_a_committed_action_goal(self) -> None:
        player = SimpleNamespace(_committed_goal=((1, 1), True, 10))
        self.assertEqual(_goal_source(player, (1, 1)), "action")

    def test_a_committed_positioning_goal(self) -> None:
        player = SimpleNamespace(_committed_goal=((1, 1), False, 10))
        self.assertEqual(_goal_source(player, (1, 1)), "positioning")


class TestRunProbeTotals(SimpleTestCase):
    """Exact totals over hand-built players, with the round itself replaced."""

    def test_it_totals_each_role_over_its_players(self) -> None:
        def finished(active: int, points: int, attack: int) -> SimpleNamespace:
            return SimpleNamespace(
                role="scout",
                mode_ticks={Mode.ATTACK: attack, Mode.CONTROL: 100 - attack},
                counters=SimpleNamespace(
                    times_tagged_in_reset_window=0,
                    points_scored=points,
                    tags_made=0,
                    times_tagged=0,
                    shots_missed=0,
                    reaction_shots=0,
                    follow_up_shots=0,
                    lives_lost_to_nukes=0,
                ),
                ticks_active=active,
                was_eliminated_at=SURVIVED_SENTINEL,
            )

        seeds_played = []

        def fake_round(self, red, blue, movement_ctx=None):
            seeds_played.append(random.random())
            return {}, [finished(450, 100, 80)], [finished(900, 300, 40)]

        with patch.object(BatchSimulator, "ROUND_TICKS", 1800):
            with patch.object(BatchSimulator, "_simulate_round", fake_round):
                result = run_probe(None, [7, 8])

        scout = result.roles["scout"]
        self.assertAlmostEqual(scout.not_active_share, 1 - 2700 / 7200)
        self.assertEqual(scout.mean_points, 200)
        self.assertEqual(scout.mode_share, {"attack": 0.6, "control": 0.4})
        self.assertEqual(set(result.sharing_by_seed), {7, 8})
        # Each round starts from its own seed.
        self.assertEqual(
            seeds_played, [random.Random(7).random(), random.Random(8).random()]
        )

    def test_progress_hears_each_finished_round(self) -> None:
        # MECH-25 retro: a long probe reports each round as it finishes.
        def fake_round(self, red, blue, movement_ctx=None):
            return {}, [], []

        reported: list[tuple[int, int]] = []
        with patch.object(BatchSimulator, "_simulate_round", fake_round):
            run_probe(None, [7, 8, 9], progress=lambda d, t: reported.append((d, t)))
        self.assertEqual(reported, [(1, 3), (2, 3), (3, 3)])

    def test_each_seed_measures_goal_sharing_on_its_own_round(self) -> None:
        def teammate(tag_id: str) -> SimpleNamespace:
            return SimpleNamespace(
                tag_id=tag_id,
                role="scout",
                team_color="red",
                cell_row=None,
                _committed_goal=None,
            )

        # Different ticks, so a leftover goal from round 1 would still count in round 2.
        rounds = iter(
            [(1.0, {"a": (1, 1), "b": (1, 1)}), (2.0, {"a": (2, 2), "b": (3, 3)})]
        )
        goals: dict = {}

        def fake_round(self, red, blue, movement_ctx=None):
            tick, round_goals = next(rounds)
            goals.update(round_goals)
            for tag_id in round_goals:
                entrypoints.choose_goal_cell(teammate(tag_id), [], None, None, "", tick)
            return {}, [], []

        def fixed_goal(player, *args, **kwargs):
            return goals[player.tag_id]

        with patch.object(entrypoints, "choose_goal_cell", fixed_goal):
            with patch.object(BatchSimulator, "_simulate_round", fake_round):
                result = run_probe(None, [1, 2])

        self.assertEqual(result.sharing_by_seed, {1: 1.0, 2: 0.0})


def _tick(
    action: str = "tag_player",
    *,
    plans: tuple[str, ...] = (),
    active: bool = True,
    hiding: bool = False,
    holding: bool = False,
    moved: bool = False,
) -> SimpleNamespace:
    """One scripted ``plan_action`` result: what the player rolled and now shows.
    ``moved``: on a map round (``_probe_scripted(on_map=True)``), the Advance
    after the roll moves the player one cell."""
    return SimpleNamespace(
        action=action,
        plans=plans,
        active=active,
        hiding=hiding,
        holding=holding,
        moved=moved,
    )


def _scripted(
    *ticks: SimpleNamespace,
    role: str = "scout",
    team: str = "red",
    points: int = 0,
    tags_made: int = 0,
    eliminated_at: int = SURVIVED_SENTINEL,
    times_tagged: int = 0,
    shots_missed: int = 0,
    reaction_shots: int = 0,
    follow_up_shots: int = 0,
) -> SimpleNamespace:
    """A finished player whose ``plan_action`` calls follow ``ticks``."""
    return SimpleNamespace(
        role=role,
        team_color=team,
        script=ticks,
        cell_row=None,
        cell_col=None,
        is_active_at=lambda tick: ticks[tick].active,
        is_hiding=False,
        is_holding=False,
        last_chosen_action="",
        mode_ticks={},
        counters=SimpleNamespace(
            times_tagged_in_reset_window=0,
            points_scored=points,
            tags_made=tags_made,
            times_tagged=times_tagged,
            shots_missed=shots_missed,
            reaction_shots=reaction_shots,
            follow_up_shots=follow_up_shots,
            lives_lost_to_nukes=0,
        ),
        ticks_active=sum(1 for step in ticks if step.active),
        was_eliminated_at=eliminated_at,
    )


def _probe_scripted(
    *rounds: list[SimpleNamespace], on_map: bool = False
) -> ProbeResult:
    """Run the probe over scripted rounds, seeds 1 up, one list of players each.

    ``on_map``: each tick passes a map to ``plan_action`` and then runs the
    Advance (``BatchSimulator._advance_player``), which moves a player whose
    step says ``moved``. Map-less, there is no Advance, as in the engine."""
    remaining = iter(rounds)
    a_map = object()

    def scripted_plan(player, all_alive, tick, movement_ctx=None, **kwargs):
        step = player.script[tick]
        player.last_chosen_action = step.action
        player.is_hiding = step.hiding
        player.is_holding = step.holding
        return [{"type": plan, "actor": player} for plan in step.plans]

    def scripted_advance(self, player, all_alive, tick, movement_ctx, prev_action):
        if player.script[tick].moved:
            player.cell_col = (player.cell_col or 0) + 1

    def fake_round(self, red, blue, movement_ctx=None):
        players = next(remaining)
        ctx = a_map if on_map else None
        for tick in range(max((len(p.script) for p in players), default=0)):
            live = [p for p in players if tick < len(p.script)]
            for player in live:
                entrypoints.plan_action(player, [], tick, ctx, time_domain="ticks")
            if on_map:
                for player in live:
                    self._advance_player(player, [], tick, ctx, "")
        return {}, players, []

    with patch.object(entrypoints, "plan_action", scripted_plan):
        with patch.object(BatchSimulator, "_advance_player", scripted_advance):
            with patch.object(BatchSimulator, "_simulate_round", fake_round):
                return run_probe(None, range(1, len(rounds) + 1))


class TestActionShares(SimpleTestCase):
    def test_action_share_counts_active_rolls_only(self) -> None:
        player = _scripted(
            _tick("tag_player"),
            _tick("tag_player"),
            _tick("tag_player"),
            _tick("hide"),
            _tick("hide", active=False),
            _tick("only_move", active=False),
        )
        share = _probe_scripted([player]).roles["scout"].action_share
        self.assertEqual(share["tag_player"], 0.75)
        self.assertEqual(share["hide"], 0.25)
        self.assertEqual(share["only_move"], 0.0)

    def test_every_action_has_a_share_so_the_shape_is_fixed(self) -> None:
        share = _probe_scripted([_scripted(_tick("hold"))]).roles["scout"].action_share
        self.assertEqual(
            set(share),
            {
                "tag_player",
                "only_move",
                "hide",
                "capture_base",
                "use_special",
                "resupply_ally",
                "missile_player",
                "request_resupply",
                "hold",
                "dodge",  # MECH-24: the 10th Action slot
            },
        )


class TestEmptyRollShare(SimpleTestCase):
    def test_it_is_a_share_of_that_actions_active_rolls(self) -> None:
        player = _scripted(
            _tick("tag_player", plans=("tag",)),
            _tick("tag_player"),
            _tick("tag_player"),
            _tick("tag_player"),
            _tick("hide", plans=("hide",)),
            _tick("capture_base"),
            # A Downed pack plans nothing; that is no empty Active roll.
            _tick("hide", active=False),
        )
        share = _probe_scripted([player]).roles["scout"].empty_roll_share
        self.assertEqual(share["tag_player"], 0.75)
        self.assertEqual(share["hide"], 0.0)
        self.assertEqual(share["capture_base"], 1.0)

    def test_an_action_never_rolled_is_zero(self) -> None:
        share = _probe_scripted([_scripted(_tick())]).roles["scout"].empty_roll_share
        self.assertEqual(share["hold"], 0.0)


class TestStillShare(SimpleTestCase):
    # MECH-23 (#606): a hider walks to its hide cell, so on a map a hiding
    # player is still only on an Active tick its Advance did not move it. The
    # two map-less tests below hold as before: with no map there is no Advance.
    def test_on_a_map_a_walking_hider_is_not_still(self) -> None:
        player = _scripted(
            _tick("hide", hiding=True, moved=True),
            _tick("hide", hiding=True),
            _tick("tag_player", hiding=True, moved=True),
            _tick("tag_player", hiding=True),
            # The tick of a hide roll: the flag still reads False at the roll.
            _tick("hide", moved=True),
            _tick("hide"),
            _tick("only_move", moved=True),
            _tick("only_move"),
        )
        share = _probe_scripted([player], on_map=True).roles["scout"].still_share
        self.assertEqual(share, 3 / 8)

    def test_on_a_map_hold_and_a_capture_roll_count_as_today(self) -> None:
        player = _scripted(
            _tick("hold", holding=True),
            _tick("capture_base"),
            _tick("tag_player", moved=True),
            _tick("tag_player"),
        )
        share = _probe_scripted([player], on_map=True).roles["scout"].still_share
        self.assertEqual(share, 0.5)

    def test_on_a_map_a_hider_not_active_is_on_neither_side(self) -> None:
        player = _scripted(
            _tick("hide", hiding=True),
            _tick("tag_player", moved=True),
            _tick("hide", active=False, hiding=True),
        )
        share = _probe_scripted([player], on_map=True).roles["scout"].still_share
        self.assertEqual(share, 0.5)

    def test_hiding_holding_and_a_capture_roll_count_as_still(self) -> None:
        # Map-less: no Advance, so a hider does not move.
        player = _scripted(
            _tick("tag_player", hiding=True),
            _tick("hold", holding=True),
            _tick("capture_base"),
            _tick("tag_player"),
            _tick("only_move"),
            _tick("only_move"),
            _tick("only_move"),
            _tick("only_move"),
        )
        self.assertEqual(_probe_scripted([player]).roles["scout"].still_share, 3 / 8)

    def test_the_tick_of_a_hide_roll_is_still(self) -> None:
        # The dispatch sets is_hiding after plan_action, so the flag still reads
        # False at the roll. Map-less, the hider does not move on this tick.
        player = _scripted(_tick("hide"), _tick("tag_player"))
        self.assertEqual(_probe_scripted([player]).roles["scout"].still_share, 0.5)

    def test_only_active_ticks_count_on_either_side_of_the_share(self) -> None:
        player = _scripted(
            _tick("hide", hiding=True),
            _tick("tag_player"),
            _tick("hide", active=False, hiding=True),
            _tick("hold", active=False, holding=True),
            _tick("capture_base", active=False),
        )
        self.assertEqual(_probe_scripted([player]).roles["scout"].still_share, 0.5)


class TestHoldMeasures(SimpleTestCase):
    def test_hold_share_is_the_active_ticks_holding(self) -> None:
        player = _scripted(
            _tick("hold", holding=True),
            _tick("tag_player"),
            _tick("tag_player"),
            _tick("tag_player"),
            # Time not Active is on neither side of the share.
            _tick("hold", active=False, holding=True),
        )
        self.assertEqual(_probe_scripted([player]).roles["scout"].hold_share, 0.25)

    def test_a_hold_run_ends_when_the_player_stops_holding(self) -> None:
        player = _scripted(
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("tag_player"),
            _tick("hold", holding=True),
        )
        # Runs of 3 and 1; the last is still open when the round ends.
        self.assertEqual(_probe_scripted([player]).roles["scout"].hold_run, 2.0)

    def test_a_tick_not_active_neither_extends_nor_ends_a_hold_run(self) -> None:
        player = _scripted(
            _tick("hold", holding=True),
            _tick("hold", active=False, holding=True),
            _tick("hold", active=False, holding=True),
            _tick("hold", holding=True),
        )
        self.assertEqual(_probe_scripted([player]).roles["scout"].hold_run, 2.0)

    def test_holding_only_while_not_active_is_no_run(self) -> None:
        player = _scripted(_tick("hold", active=False, holding=True), _tick())
        self.assertEqual(_probe_scripted([player]).roles["scout"].hold_run, 0.0)

    def test_each_players_run_is_their_own(self) -> None:
        holder = _scripted(_tick("hold", holding=True), _tick("hold", holding=True))
        other = _scripted(_tick(), _tick("hold", holding=True))
        # A shared run would read 3, or split into pieces of 1.
        self.assertEqual(_probe_scripted([holder, other]).roles["scout"].hold_run, 1.5)

    def test_a_run_does_not_carry_into_the_next_round(self) -> None:
        first = _scripted(_tick("hold", holding=True))
        second = _scripted(_tick("hold", holding=True))
        self.assertEqual(
            _probe_scripted([first], [second]).roles["scout"].hold_run, 1.0
        )


class TestBySeed(SimpleTestCase):
    def test_each_seed_measures_its_own_round_and_roles_pool_them(self) -> None:
        low = _scripted(_tick("hold", holding=True), _tick(), points=100)
        high = _scripted(
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("hide"),
            points=300,
        )
        result = _probe_scripted([low], [high])

        first, second = result.by_seed[1]["scout"], result.by_seed[2]["scout"]
        self.assertEqual((first.mean_points, second.mean_points), (100, 300))
        self.assertEqual((first.hold_run, second.hold_run), (1.0, 3.0))
        self.assertEqual((first.hold_share, second.hold_share), (0.5, 0.75))
        self.assertEqual(first.action_share["hide"], 0.0)
        self.assertEqual(second.action_share["hide"], 0.25)
        pooled = result.roles["scout"]
        self.assertEqual(pooled.mean_points, 200)
        self.assertEqual(pooled.hold_run, 2.0)
        self.assertEqual(pooled.hold_share, 4 / 6)

    def test_a_run_open_at_the_end_of_a_round_stays_in_that_round(self) -> None:
        result = _probe_scripted(
            [_scripted(_tick("hold", holding=True))],
            [_scripted(_tick())],
        )
        self.assertEqual(result.by_seed[1]["scout"].hold_run, 1.0)
        self.assertEqual(result.by_seed[2]["scout"].hold_run, 0.0)


class TestPerRoundCounts(SimpleTestCase):
    def test_tags_per_round_counts_planned_tag_shots_per_player_round(self) -> None:
        one = _scripted(
            _tick("tag_player", plans=("tag",)),
            # A Scout's special plans two Shots from one roll.
            _tick("tag_player", plans=("tag", "tag")),
            # An empty roll is no Shot.
            _tick("tag_player"),
        )
        other = _scripted(_tick("tag_player", plans=("tag",)))
        again = _scripted(_tick("hide", plans=("hide",)))
        measures = _probe_scripted([one, other], [again]).roles["scout"]
        self.assertEqual(measures.tags_per_round, 4 / 3)

    def test_resupplies_per_round_counts_both_resupply_plans(self) -> None:
        medic = _scripted(
            _tick("resupply_ally", plans=("resupply_lives",)),
            _tick("resupply_ally"),
            role="medic",
        )
        ammo = _scripted(
            _tick("resupply_ally", plans=("resupply_ammo",)),
            _tick("resupply_ally", plans=("resupply_ammo",)),
            role="ammo",
        )
        roles = _probe_scripted([medic, ammo]).roles
        self.assertEqual(roles["medic"].resupplies_per_round, 1.0)
        self.assertEqual(roles["ammo"].resupplies_per_round, 2.0)


def _capturer(role: str, team: str, shots: int = 30) -> PlayerState:
    return PlayerState(
        tag_id=f"{team}-{role}",
        name=f"{team} {role}",
        team_color=team,
        role=role,
        accuracy=50,
        survival=50,
        starting_lives=10,
        starting_shots=shots,
        final_lives=10,
        final_shots=shots,
    )


def _probe_captures(*rounds: list[tuple[PlayerState, int]]) -> ProbeResult:
    """Each round is (player, base_id) capture attempts, then the round-end award."""
    remaining = iter(rounds)

    def fake_round(self, red, blue, movement_ctx=None):
        attempts = next(remaining)
        for player, base_id in attempts:
            self._capture_base(player, base_id)
        players = list({id(player): player for player, _ in attempts}.values())
        for player in players:
            self._award_bases(player)
        return {}, players, []

    with patch.object(BatchSimulator, "_simulate_round", fake_round):
        return run_probe(None, range(1, len(rounds) + 1))


class TestLiveCaptures(SimpleTestCase):
    def test_captures_per_round_counts_each_live_capture_per_player_round(self) -> None:
        commander = _capturer("commander", "red")
        heavy = _capturer("heavy", "red")
        roles = _probe_captures(
            [(commander, 15), (commander, 14), (heavy, 15)],
        ).roles
        self.assertEqual(roles["commander"].captures_per_round, 2.0)
        self.assertEqual(roles["heavy"].captures_per_round, 1.0)

    def test_the_round_end_award_is_not_a_live_capture(self) -> None:
        survivor = _capturer("commander", "red")
        result = _probe_captures([(survivor, 15)])
        # The award scored the opposing Base, which the player never captured.
        self.assertTrue(survivor.opposing_base_destroyed)
        self.assertEqual(result.roles["commander"].captures_per_round, 1.0)

    def test_an_attempt_short_of_shots_is_no_capture(self) -> None:
        short = _capturer("commander", "red", shots=2)
        result = _probe_captures([(short, 15)])
        self.assertEqual(result.roles["commander"].captures_per_round, 0.0)

    def test_captures_are_kept_per_team_per_seed(self) -> None:
        result = _probe_captures(
            [
                (_capturer("commander", "red"), 15),
                (_capturer("heavy", "red"), 15),
                (_capturer("commander", "blue"), 13),
            ],
            [(_capturer("commander", "red"), 15)],
        )
        self.assertEqual(
            result.team_captures_by_seed,
            {1: {"red": 2, "blue": 1}, 2: {"red": 1, "blue": 0}},
        )

    def test_it_puts_the_capture_spy_back(self) -> None:
        before = entrypoints._capture_base_shared
        _probe_captures([(_capturer("commander", "red"), 15)])
        self.assertIs(entrypoints._capture_base_shared, before)


class TestRunProbe(TestCase):
    result: ProbeResult

    @classmethod
    def setUpTestData(cls) -> None:
        cls.movement_ctx, _ = load_map_context(load_map_fixture(_SYRACUSE))
        cls.result = run_probe(cls.movement_ctx, [1, 2])

    def test_every_role_is_measured(self) -> None:
        self.assertEqual(set(self.result.roles), _ROLES)

    def test_the_shares_of_each_role_add_up(self) -> None:
        for role, measures in self.result.roles.items():
            with self.subTest(role=role):
                self.assertAlmostEqual(sum(measures.mode_share.values()), 1.0)
                self.assertAlmostEqual(sum(measures.goal_share.values()), 1.0)
                self.assertEqual(
                    set(measures.goal_share), {"action", "positioning", "override"}
                )
                self.assertTrue(0.0 <= measures.not_active_share <= 1.0)

    def test_each_role_measures_distance_to_its_own_target(self) -> None:
        for role, target in (
            ("commander", "enemy Medic/Ammo"),
            ("heavy", "enemy Medic/Ammo"),
            ("scout", "enemy Medic/Ammo"),
            ("medic", "own Heavy"),
            ("ammo", "own Heavy"),
        ):
            with self.subTest(role=role):
                self.assertEqual(self.result.roles[role].target, target)
                self.assertGreater(self.result.roles[role].squares_to_target, 0.0)

    def test_goal_sharing_is_reported_per_seed(self) -> None:
        self.assertEqual(set(self.result.sharing_by_seed), {1, 2})

    def test_the_same_seeds_give_the_same_result(self) -> None:
        self.assertEqual(run_probe(self.movement_ctx, [1, 2]), self.result)

    def test_it_puts_the_spies_back(self) -> None:
        self.assertEqual(entrypoints.choose_goal_cell.__name__, "choose_goal_cell")
        self.assertEqual(entrypoints.plan_action.__name__, "plan_action")
        self.assertEqual(entrypoints._capture_base_shared.__name__, "capture_base")

    def test_observing_draws_no_rng(self) -> None:
        # The round played by hand, unobserved, leaves the RNG where the probe does
        # and scores the same points, so the probe saw the round the seed plays.
        random.seed(1)
        _, reds, blues = BatchSimulator()._simulate_round(
            _default_roster("red"),
            _default_roster("blue"),
            movement_ctx=self.movement_ctx,
        )
        unobserved = random.getstate()
        points = [p.counters.points_scored for p in reds + blues]

        observed = run_probe(self.movement_ctx, [1])

        self.assertEqual(random.getstate(), unobserved)
        for role, measures in observed.roles.items():
            with self.subTest(role=role):
                scores = [
                    score
                    for player, score in zip(reds + blues, points)
                    if player.role == role
                ]
                self.assertEqual(measures.mean_points, sum(scores) / len(scores))
        # CAL-03a: the missile and Resupply observers ran in that same round, and
        # the counts they read match the players' own.
        life_resupplies = sum(
            m.life_resupplies.mean * self._count(reds + blues, role)
            for role, m in observed.roles.items()
        )
        self.assertGreater(life_resupplies, 0)
        missiled = sum(p.counters.times_missiled for p in reds + blues)
        missile_lives = sum(
            m.lives_lost["missile"].mean * self._count(reds + blues, role)
            for role, m in observed.roles.items()
        )
        self.assertEqual(missile_lives > 0, missiled > 0)
        self.assertEqual(EventLog.resupply_lives.__name__, "resupply_lives")
        self.assertEqual(BatchSimulator._complete_missile.__name__, "_complete_missile")
        # CAL-04a: the visit, end-reason, nuke and Medic-Ammo observers ran in that
        # same round too.
        starts = sum(
            observed.roles[role].engine_visits.normal_starts.mean
            + observed.roles[role].engine_visits.critical_starts.mean
            for role in ("commander", "heavy", "scout")
        )
        self.assertGreater(starts, 0.0)
        ends = observed.roles["commander"].engine_visits.end_share
        self.assertAlmostEqual(sum(m.mean for m in ends.values()), 100.0)
        self.assertIsNotNone(observed.roles["ammo"].medic_distance_median)
        band_lives = sum(
            m.mean for m in observed.roles["medic"].lives_by_band["tag"].values()
        )
        self.assertAlmostEqual(
            band_lives, observed.roles["medic"].lives_lost["tag"].mean
        )
        self.assertEqual(resupply_visit.visit_step.__name__, "visit_step")
        self.assertEqual(resupply_visit.end_visit.__name__, "end_visit")
        # MECH-24c: the Lock start, cancel and dodge observers ran in that same
        # round: its missiles are the ones the players took, and Locks were
        # planned against, dodged and rolled.
        locks = observed.locks
        self.assertEqual(
            sum(sum(per_round) for per_round in locks.missiles.values()),
            sum(p.counters.times_missiled for p in reds + blues),
        )
        self.assertGreater(locks.all_locks[0], 0.0)
        self.assertGreater(sum(locks.locked_plans.values()), 0)
        self.assertGreater(sum(locks.dodge_rolls.values()), 0)
        cancelled = sum(m.mean for e, m in locks.endings["all"].items() if e != "open")
        self.assertGreater(cancelled, locks.conversion["all"].mean)
        self.assertEqual(
            entrypoints._start_missile_lock_shared.__name__, "start_missile_lock"
        )
        self.assertEqual(entrypoints.resolve_dodge.__name__, "resolve_dodge")
        self.assertEqual(EventLog.lock_cancelled.__name__, "lock_cancelled")
        # MOVE-10 / MECH-18: the watched Downed ticks and the Re-sightings too.
        sight = observed.sight
        self.assertGreater(sight.watched_ticks.mean, 0.0)
        self.assertGreaterEqual(sight.walking.mean, sight.moved.mean)
        self.assertEqual(
            sight.reset_tags.mean,
            sum(p.counters.times_tagged_in_reset_window for p in reds + blues),
        )
        self.assertGreater(sight.resightings.mean, 0.0)
        shares = [sight.shot_within[window].mean for window in (0, 1, 4)]
        self.assertEqual(shares, sorted(shares))
        self.assertGreater(shares[0], 0.0)
        for name in ("_move_player_in_memory", "_collect_overwatch_attempts"):
            self.assertEqual(getattr(BatchSimulator, name).__name__, name)

    @staticmethod
    def _count(players: list, role: str) -> int:
        return sum(1 for p in players if p.role == role)

    def test_every_role_measures_its_actions(self) -> None:
        # The real round feeds the Action measures, not just the scripted ones.
        for role, measures in self.result.roles.items():
            with self.subTest(role=role):
                self.assertAlmostEqual(sum(measures.action_share.values()), 1.0)
                self.assertGreater(measures.still_share, 0.0)
                self.assertTrue(0.0 <= measures.hold_share <= 1.0)
        self.assertGreater(self.result.roles["commander"].tags_per_round, 0.0)
        self.assertGreater(self.result.roles["medic"].resupplies_per_round, 0.0)
        self.assertGreater(self.result.roles["commander"].hold_run, 0.0)

    def test_by_seed_holds_every_role_for_every_seed(self) -> None:
        self.assertEqual(set(self.result.by_seed), {1, 2})
        for seed, roles in self.result.by_seed.items():
            with self.subTest(seed=seed):
                self.assertEqual(set(roles), _ROLES)

    def test_a_non_scout_role_reacts_on_seed_1(self) -> None:
        # CAL-02a bug A: the round the probe plays on seed 1, taken from its
        # players' counters. Before the fix only a rapid-fire Scout, whose
        # cooldown rounds to 0 ticks, ever made a Reaction shot.
        random.seed(1)
        _, reds, blues = BatchSimulator()._simulate_round(
            _default_roster("red"),
            _default_roster("blue"),
            movement_ctx=self.movement_ctx,
        )
        reactions = sum(
            p.counters.reaction_shots for p in reds + blues if p.role != "scout"
        )
        self.assertGreater(reactions, 0)


class TestOutcomes(SimpleTestCase):
    """What landed, beside what was planned: the numbers real play is compared with."""

    def test_tags_made_is_per_player_round(self) -> None:
        result = _probe_scripted(
            [_scripted(_tick(), tags_made=30), _scripted(_tick(), tags_made=10)]
        )
        self.assertEqual(result.roles["scout"].tags_made_per_round, 20)

    def test_eliminated_share_counts_the_player_rounds_that_ended_out(self) -> None:
        result = _probe_scripted(
            [
                _scripted(_tick(), eliminated_at=600),
                _scripted(_tick()),
                _scripted(_tick(), eliminated_at=1000),
                _scripted(_tick()),
            ]
        )
        scout = result.roles["scout"]
        self.assertEqual(scout.eliminated_share, 0.5)
        self.assertEqual(scout.elimination_tick, 800)

    def test_with_no_elimination_there_is_no_tick(self) -> None:
        result = _probe_scripted([_scripted(_tick())])
        self.assertEqual(result.roles["scout"].eliminated_share, 0.0)
        self.assertIsNone(result.roles["scout"].elimination_tick)

    def test_they_print_per_role(self) -> None:
        lines = format_result(
            _probe_scripted(
                [_scripted(_tick(), tags_made=30, eliminated_at=600)],
                [_scripted(_tick(), tags_made=10, eliminated_at=1000)],
            )
        )
        self.assertIn("  Tags made per round: 20.0 +/- 10.0 (10.0-30.0)", lines)
        self.assertIn("  Eliminated %: 100.0 +/- 0.0 (100.0-100.0)", lines)
        self.assertIn("  Elimination tick: 800 +/- 200 (600-1000)", lines)

    def test_a_seed_with_no_elimination_is_left_out_of_the_tick(self) -> None:
        lines = format_result(
            _probe_scripted(
                [_scripted(_tick(), eliminated_at=600)], [_scripted(_tick())]
            )
        )
        self.assertIn("  Elimination tick: 600 +/- 0 (600-600)", lines)

    def test_a_role_nobody_eliminated_prints_none(self) -> None:
        lines = format_result(_probe_scripted([_scripted(_tick())]))
        self.assertIn("  Elimination tick: none", lines)


class TestTagMeasures(SimpleTestCase):
    """CAL-02 (#567): the tag measures, each a mean over player-rounds with its
    standard error over those player-rounds."""

    def test_times_tagged_is_the_mean_over_player_rounds(self) -> None:
        result = _probe_scripted(
            [_scripted(_tick(), times_tagged=1), _scripted(_tick(), times_tagged=5)]
        )
        measure = result.roles["scout"].times_tagged
        self.assertEqual(measure.mean, 3.0)
        # The sample deviation of 1 and 5 is sqrt(8), over the root of two players.
        self.assertEqual(measure.se, 2.0)

    def test_shots_fired_are_the_tags_made_plus_the_misses(self) -> None:
        result = _probe_scripted(
            [
                _scripted(_tick(), tags_made=30, shots_missed=10),
                _scripted(_tick(), tags_made=10, shots_missed=10),
            ]
        )
        self.assertEqual(result.roles["scout"].shots_fired.mean, 30.0)

    def test_reaction_and_follow_up_shots_made_are_per_player_round(self) -> None:
        result = _probe_scripted(
            [
                _scripted(_tick(), reaction_shots=2, follow_up_shots=1),
                _scripted(_tick(), reaction_shots=0, follow_up_shots=0),
            ]
        )
        self.assertEqual(result.roles["scout"].reaction_shots.mean, 1.0)
        self.assertEqual(result.roles["scout"].follow_up_shots.mean, 0.5)

    def test_active_share_and_tags_per_active_minute(self) -> None:
        # 900 of 1800 ticks Active is 7.5 minutes on the floor for 30 Tags.
        player = _scripted(_tick(), tags_made=30)
        player.ticks_active = 900
        result = _probe_scripted([player])
        self.assertEqual(result.roles["scout"].active_share.mean, 0.5)
        self.assertEqual(result.roles["scout"].tags_per_active_minute.mean, 4.0)

    def test_a_player_never_active_has_no_tags_per_minute(self) -> None:
        player = _scripted(_tick(active=False), tags_made=3)
        self.assertEqual(
            _probe_scripted([player]).roles["scout"].tags_per_active_minute.mean, 0.0
        )

    def test_mode_shares_are_over_the_round_ticks(self) -> None:
        # Eliminated at mid-round: the Mode ticks stop, the round does not.
        player = _scripted(_tick(), eliminated_at=1350)
        player.mode_ticks = {Mode.ATTACK: 900, Mode.CONTROL: 450}
        result = _probe_scripted([player])
        self.assertEqual(
            result.roles["scout"].mode_round_share, {"attack": 0.5, "control": 0.25}
        )
        # The existing share over the Mode ticks is unchanged.
        self.assertEqual(
            result.roles["scout"].mode_share, {"attack": 2 / 3, "control": 1 / 3}
        )


def _enemy(team: str, lives: int) -> SimpleNamespace:
    return SimpleNamespace(role="scout", team_color=team, final_lives=lives)


class TestEnemiesOnFloorPerActiveRoll(SimpleTestCase):
    def test_it_counts_the_enemies_with_lives_at_each_active_roll(self) -> None:
        player = _scripted(_tick(), _tick(), _tick(active=False))
        floors = iter(
            [
                [
                    _enemy("blue", 3),
                    _enemy("blue", 1),
                    _enemy("blue", 0),
                    _enemy("red", 5),
                ],
                [
                    _enemy("blue", 3),
                    _enemy("blue", 1),
                    _enemy("blue", 1),
                    _enemy("blue", 2),
                ],
                # Not Active: not a roll, whatever the floor holds.
                [_enemy("blue", 1)],
            ]
        )

        def scripted_plan(player, all_alive, tick, movement_ctx=None, **kwargs):
            player.last_chosen_action = "tag_player"
            return []

        def fake_round(self, red, blue, movement_ctx=None):
            for tick in range(3):
                entrypoints.plan_action(player, next(floors), tick, None)
            return {}, [player], []

        with patch.object(entrypoints, "plan_action", scripted_plan):
            with patch.object(BatchSimulator, "_simulate_round", fake_round):
                result = run_probe(None, [1])

        self.assertEqual(
            result.roles["scout"].enemies_on_floor_per_active_roll.mean, 3.0
        )


def _probe_shots(*rounds: list[tuple]) -> ProbeResult:
    """Run the probe over rounds of scripted Shots, seeds 1 up.

    Each Shot is ``(attacker, defender, tick, landed)`` with ``landed`` one of
    ``"hit"``, ``"down"`` (a Downing Hit) or ``"miss"``; the scripted resolve moves
    the counters the way the engine does and returns the ``ShotOutcome``.
    """
    remaining = iter(rounds)
    landing: list[str] = []

    def scripted_resolve(attacker, defender, tick, *, kind, ctx, chain_depth=0):
        landed = landing.pop()
        if landed == "miss":
            attacker.counters.shots_missed += 1
            return ShotOutcome(False, False, False)
        attacker.counters.tags_made += 1
        defender.counters.times_tagged += 1
        return ShotOutcome(True, landed == "down", False)

    def fake_round(self, red, blue, movement_ctx=None):
        shots = next(remaining)
        players: dict[int, SimpleNamespace] = {}
        for attacker, defender, tick, landed in shots:
            players.setdefault(id(attacker), attacker)
            players.setdefault(id(defender), defender)
            landing.append(landed)
            entrypoints.resolve_shot(attacker, defender, tick, kind="initial", ctx=None)
        return {}, list(players.values()), []

    with patch.object(entrypoints, "resolve_shot", scripted_resolve):
        with patch.object(BatchSimulator, "_simulate_round", fake_round):
            return run_probe(None, range(1, len(rounds) + 1))


class TestWhoTagsWhom(SimpleTestCase):
    def test_three_hits_fill_the_attacker_by_defender_matrix_per_round(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        medic = _scripted(_tick(), role="medic", team="red")
        result = _probe_shots(
            [
                (commander, scout, 10, "hit"),
                (commander, scout, 12, "hit"),
                (scout, medic, 20, "down"),
                (commander, medic, 30, "miss"),
            ],
            [
                (
                    _scripted(_tick(), role="heavy"),
                    _scripted(_tick(), team="blue"),
                    5,
                    "miss",
                )
            ],
        )
        # Two rounds, so the three Hits read per round.
        self.assertEqual(result.who_tags_whom["commander"]["scout"], 1.0)
        self.assertEqual(result.who_tags_whom["scout"]["medic"], 0.5)
        self.assertEqual(result.who_tags_whom["commander"]["medic"], 0.0)
        self.assertEqual(result.who_tags_whom["heavy"]["scout"], 0.0)

    def test_a_downing_hit_is_a_down_given_a_down_taken_and_a_matrix_cell(self) -> None:
        heavy = _scripted(_tick(), role="heavy", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        ammo = _scripted(_tick(), role="ammo", team="blue")
        result = _probe_shots(
            [
                (heavy, scout, 10, "down"),
                # A Hit that does not Down is a Tag, not a Down.
                (heavy, ammo, 11, "hit"),
                (heavy, ammo, 12, "miss"),
            ]
        )
        self.assertEqual(result.roles["heavy"].downs_given.mean, 1.0)
        self.assertEqual(result.roles["scout"].downs_taken.mean, 1.0)
        self.assertEqual(result.roles["ammo"].downs_taken.mean, 0.0)
        self.assertEqual(result.who_downs_whom["heavy"]["scout"], 1.0)
        self.assertEqual(result.who_downs_whom["heavy"]["ammo"], 0.0)
        self.assertEqual(result.who_tags_whom["heavy"]["ammo"], 1.0)

    def test_the_hiding_miss_measure_is_retired(self) -> None:
        # MECH-23 (#606): replaces
        # test_a_miss_at_a_hiding_defender_is_counted_against_the_attacker.
        # The hiding miss is gone, so the probe no longer measures misses at a
        # hider; a miss at one is an ordinary Shot fired.
        scout = _scripted(_tick(), role="scout", team="red")
        hidden = _scripted(_tick(), role="medic", team="blue")
        hidden.is_hiding = True
        result = _probe_shots([(scout, hidden, 10, "miss"), (scout, hidden, 13, "hit")])
        self.assertFalse(hasattr(result.roles["scout"], "hiding_misses"))
        self.assertEqual(result.roles["scout"].shots_fired.mean, 2.0)


class TestShotCadence(SimpleTestCase):
    def test_the_gaps_between_a_players_shots_fill_the_bins_and_the_median(
        self,
    ) -> None:
        scout = _scripted(_tick(), role="scout", team="red")
        target = _scripted(_tick(), role="heavy", team="blue")
        # Gaps of 1, 2, 4, 10, 20, 60, 120 and 121 ticks: one per bin, the last two
        # in the top one; a miss is a shot too.
        ticks = [0, 1, 3, 7, 17, 37, 97, 217, 338]
        result = _probe_shots(
            [(scout, target, tick, "miss" if tick == 3 else "hit") for tick in ticks]
        )
        cadence = result.roles["scout"].cadence
        self.assertEqual(cadence.median, 15.0)
        self.assertEqual(
            cadence.bin_share,
            {
                "<=1t": 0.125,
                "2t": 0.125,
                "3-4t": 0.125,
                "5-10t": 0.125,
                "11-20t": 0.125,
                "21-60t": 0.125,
                "61-120t": 0.125,
                "120t+": 0.125,
            },
        )

    def test_each_players_shots_are_their_own_and_a_round_starts_afresh(self) -> None:
        one = _scripted(_tick(), role="scout", team="red")
        other = _scripted(_tick(), role="scout", team="red")
        target = _scripted(_tick(), role="heavy", team="blue")
        result = _probe_shots(
            [
                (one, target, 0, "hit"),
                (other, target, 1, "hit"),
                (one, target, 3, "hit"),
            ],
            [(one, target, 100, "hit")],
        )
        # One gap of 3 ticks; the other player's shot and the next round add none.
        self.assertEqual(result.roles["scout"].cadence.median, 3.0)
        self.assertEqual(result.roles["scout"].cadence.bin_share["3-4t"], 1.0)

    def test_a_player_with_one_shot_has_no_median(self) -> None:
        result = _probe_shots(
            [(_scripted(_tick()), _scripted(_tick(), team="blue"), 0, "hit")]
        )
        self.assertIsNone(result.roles["scout"].cadence.median)

    def test_the_shot_observer_is_put_back(self) -> None:
        _probe_shots([(_scripted(_tick()), _scripted(_tick(), team="blue"), 0, "hit")])
        self.assertEqual(entrypoints.resolve_shot.__name__, "resolve_shot")
        self.assertEqual(shot.resolve_shot.__name__, "resolve_shot")


def _probe_round_of(players: list, wipe: int = SURVIVED_SENTINEL, play=None):
    """One probed round whose players are ``players``; ``play(sim)`` runs inside
    the round (the observers installed) and ``wipe`` is the round's team-wipe
    tick."""

    def fake_round(self, red, blue, movement_ctx=None):
        if play is not None:
            play(self)
        return {"eliminated_at": wipe}, players, []

    with patch.object(BatchSimulator, "_simulate_round", fake_round):
        return run_probe(None, [1])


class TestSurvivalAndMinutesInPlay(SimpleTestCase):
    """CAL-03a (#589): survival by minute, minutes in play, Tag Downs per minute."""

    def test_survival_is_the_share_still_in_play_at_each_minute(self) -> None:
        result = _probe_scripted(
            [
                _scripted(_tick(), eliminated_at=500),
                _scripted(_tick(), eliminated_at=900),
                _scripted(_tick()),
            ]
        )
        survival = result.roles["scout"].survival
        self.assertEqual(sorted(survival), [5, 7, 9, 11])
        self.assertAlmostEqual(survival[5].mean, 200 / 3)
        self.assertAlmostEqual(survival[9].mean, 100 / 3)
        # Eliminated on the minute's own tick: still in play at that minute.
        at_the_tick = _probe_scripted([_scripted(_tick(), eliminated_at=600)])
        self.assertEqual(at_the_tick.roles["scout"].survival[5].mean, 100.0)
        self.assertEqual(at_the_tick.roles["scout"].survival[7].mean, 0.0)

    def test_minutes_in_play_leave_out_the_time_after_a_wipe(self) -> None:
        survivor = _scripted(_tick())
        out = _scripted(_tick(), eliminated_at=600)
        result = _probe_round_of([survivor, out], wipe=1200)
        # The survivor plays to the wipe at 10 minutes, the other to minute 5.
        self.assertEqual(result.roles["scout"].minutes_in_play.mean, 7.5)

    def test_without_a_wipe_a_survivor_plays_the_whole_round(self) -> None:
        result = _probe_round_of([_scripted(_tick())])
        self.assertEqual(result.roles["scout"].minutes_in_play.mean, 15.0)

    def test_tag_downs_per_minute_in_play(self) -> None:
        heavy = _scripted(_tick(), role="heavy", team="red", eliminated_at=240)
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots([(heavy, scout, 10, "down"), (heavy, scout, 20, "down")])
        # Two Downs in two minutes in play.
        self.assertEqual(result.roles["heavy"].tag_downs_per_minute_in_play.mean, 1.0)


def _resupplied(role: str = "scout", team: str = "red") -> PlayerState:
    player = _capturer(role, team)
    player.final_lives = 3
    return player


class TestLivesLostByCause(SimpleTestCase):
    """CAL-03a (#589): the lives each player lost to Tags, missiles and nukes."""

    def test_each_cause_counts_the_lives_it_took(self) -> None:
        commander = _capturer("commander", "red")
        scout = _resupplied("scout", "blue")  # 3 lives

        def play(sim) -> None:
            sim._complete_missile(commander, scout, 100)  # 3 -> 1
            sim._complete_nuke(commander, 200, [scout])  # 1 -> 0

        result = _probe_round_of([commander, scout], play=play)
        lost = result.roles["scout"].lives_lost
        self.assertEqual(sorted(lost), ["missile", "nuke", "tag"])
        self.assertEqual((lost["missile"].mean, lost["nuke"].mean), (2.0, 1.0))
        self.assertEqual(lost["tag"].mean, 0.0)

    def test_a_tag_down_is_one_life(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots(
            [(commander, scout, 1, "down"), (commander, scout, 2, "hit")]
        )
        self.assertEqual(result.roles["scout"].lives_lost["tag"].mean, 1.0)

    def test_the_missile_observer_is_put_back(self) -> None:
        _probe_round_of([_scripted(_tick())])
        self.assertEqual(BatchSimulator._complete_missile.__name__, "_complete_missile")


class TestResupplyMeasures(SimpleTestCase):
    """CAL-03a (#589): life Resupplies received, doubles and Resupply visits."""

    def _result(self, resupplies: list[tuple[int, str]]) -> ProbeResult:
        from matches.sim_helpers.event_log import EventLog

        medic, ammo = _capturer("medic", "red"), _capturer("ammo", "red")
        scout = _resupplied()

        def play(sim) -> None:
            log = EventLog()
            for tick, kind in resupplies:
                if kind == "lives":
                    log.resupply_lives(medic, scout, tick, amount=3)
                else:
                    log.resupply_ammo(ammo, scout, tick, amount=10)

        return _probe_round_of([medic, ammo, scout], play=play)

    def test_life_resupplies_count_the_lives_kind_only(self) -> None:
        result = self._result([(10, "lives"), (10, "shots"), (90, "lives")])
        self.assertEqual(result.roles["scout"].life_resupplies.mean, 2.0)
        self.assertEqual(result.roles["medic"].life_resupplies.mean, 0.0)

    def test_doubles_pair_the_two_kinds_within_one_second(self) -> None:
        # 10 + 12 pair (2 ticks); 50 and 53 are 3 ticks apart; 90 + 90 are one kind.
        result = self._result(
            [
                (10, "lives"),
                (12, "shots"),
                (50, "lives"),
                (53, "shots"),
                (90, "lives"),
                (90, "lives"),
            ]
        )
        # One double among five Resupply episodes.
        self.assertEqual(result.roles["scout"].doubles_share.mean, 20.0)
        self.assertEqual(result.doubles_share.mean, 20.0)

    def test_resupplies_within_15_seconds_are_one_visit(self) -> None:
        result = self._result(
            [
                (100, "lives"),
                (100, "shots"),
                (130, "lives"),  # 30 ticks: the same visit
                (200, "shots"),  # 70 ticks after: a new visit
                (400, "lives"),
            ]
        )
        visits = result.roles["scout"].visits
        self.assertEqual(visits.per_round.mean, 3.0)
        self.assertEqual(visits.resupplies_per_visit.mean, 5 / 3)
        self.assertEqual(visits.doubles_per_visit.mean, 1 / 3)
        # Gaps of 70 and 200 ticks: 35 and 100 seconds.
        self.assertEqual(visits.gap_seconds.mean, 67.5)
        self.assertEqual(visits.median_gap_seconds, 67.5)

    def test_a_player_never_resupplied_has_no_visit(self) -> None:
        visits = self._result([]).roles["scout"].visits
        self.assertEqual(visits.per_round.mean, 0.0)
        self.assertEqual(visits.resupplies_per_visit.mean, 0.0)
        self.assertIsNone(visits.median_gap_seconds)

    def test_the_resupply_observers_are_put_back(self) -> None:
        from matches.sim_helpers.event_log import EventLog

        self._result([(10, "lives")])
        self.assertEqual(EventLog.resupply_lives.__name__, "resupply_lives")
        self.assertEqual(EventLog.resupply_ammo.__name__, "resupply_ammo")


class TestHitRatioAndShotFirst(SimpleTestCase):
    """CAL-03a (#589): Tags made over times tagged, and the share of Tag Downs
    whose defender Tagged its attacker in the 2 s before."""

    def test_the_hit_ratio_counts_enemy_tags_only(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        heavy = _scripted(_tick(), role="heavy", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots(
            [
                (commander, scout, 1, "hit"),
                (commander, scout, 2, "hit"),
                (scout, commander, 3, "hit"),
                (heavy, commander, 4, "hit"),  # a teammate: not counted
                (commander, scout, 5, "miss"),
            ]
        )
        self.assertEqual(result.roles["commander"].hit_ratio.mean, 2.0)
        self.assertEqual(result.roles["scout"].hit_ratio.mean, 0.5)

    def test_shot_first_is_a_tag_back_within_four_ticks(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots(
            [
                (commander, scout, 10, "hit"),
                (scout, commander, 14, "down"),  # 4 ticks after: shot first
                (commander, scout, 20, "hit"),
                (scout, commander, 25, "down"),  # 5 ticks after: not
                (scout, commander, 40, "down"),  # never tagged back: not
            ]
        )
        self.assertAlmostEqual(result.roles["commander"].shot_first_share.mean, 100 / 3)
        self.assertEqual(result.roles["scout"].shot_first_share.mean, 0.0)

    def test_a_tag_in_the_same_tick_before_the_down_counts(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots(
            [(commander, scout, 10, "hit"), (scout, commander, 10, "down")]
        )
        self.assertEqual(result.roles["commander"].shot_first_share.mean, 100.0)


class TestRoundTags(SimpleTestCase):
    def test_tags_per_round_sum_both_teams(self) -> None:
        result = _probe_scripted(
            [_scripted(_tick(), tags_made=30), _scripted(_tick(), tags_made=10)],
            [_scripted(_tick(), tags_made=20)],
        )
        self.assertEqual(result.round_tags.mean, 30.0)
        self.assertEqual(result.round_tags.se, 10.0)


class TestFormatResult(SimpleTestCase):
    def _lines(self) -> list[str]:
        low = _scripted(_tick("hold", holding=True), _tick(), points=100)
        low.mode_ticks = {Mode.ATTACK: 10}
        high = _scripted(
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("hold", holding=True),
            _tick("hide", plans=("hide",)),
            points=300,
        )
        high.mode_ticks = {Mode.ATTACK: 10, Mode.CONTROL: 30}
        return format_result(_probe_scripted([low], [high]))

    def test_measures_print_the_pooled_mean_its_standard_error_and_the_range(
        self,
    ) -> None:
        # The standard error is the seeds' sample deviation over the root of their count.
        lines = self._lines()
        self.assertIn("  Mean points: 200 +/- 100 (100-300)", lines)
        self.assertIn("  Hold %: 66.7 +/- 12.5 (50.0-75.0)", lines)
        self.assertIn("  Hold run, ticks: 2.0 +/- 1.0 (1.0-3.0)", lines)
        self.assertIn("  Still %: 83.3 +/- 25.0 (50.0-100.0)", lines)

    def test_one_seed_has_a_standard_error_of_nothing(self) -> None:
        lines = format_result(_probe_scripted([_scripted(_tick(), points=100)]))
        self.assertIn("  Mean points: 100 +/- 0 (100-100)", lines)

    def test_goal_sharing_prints_its_standard_error(self) -> None:
        result = ProbeResult(
            roles={},
            sharing_by_seed={1: 0.1, 2: 0.3},
            by_seed={},
            team_captures_by_seed={1: {"red": 0, "blue": 0}},
        )
        self.assertIn(
            "Goal sharing %: mean 20.0 +/- 10.0, min 10.0, max 30.0, "
            "1 of 2 rounds at 15 or more",
            format_result(result),
        )

    def test_existing_measures_print_the_range_too(self) -> None:
        lines = self._lines()
        self.assertIn("  Not Active %: 99.8 +/- 0.1 (99.8-99.9)", lines)
        self.assertIn("  Squares to enemy Medic/Ammo: 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn(
            "  Goals %: action 0.0 (0.0-0.0), positioning 0.0 (0.0-0.0), "
            "override 0.0 (0.0-0.0)",
            lines,
        )

    def test_a_mode_missing_from_a_seed_reads_zero_for_that_seed(self) -> None:
        self.assertIn(
            "  Mode %: attack 40.0 (25.0-100.0), control 60.0 (0.0-75.0)",
            self._lines(),
        )

    def test_only_rolled_actions_print(self) -> None:
        lines = self._lines()
        self.assertIn(
            "  Action %: tag_player 16.7 (0.0-50.0), hide 16.7 (0.0-25.0), "
            "hold 66.7 (50.0-75.0)",
            lines,
        )
        self.assertIn(
            # A seed that never rolled the Action has no empty share to range over.
            "  Empty rolls %: tag_player 100.0 (100.0-100.0), hide 0.0 (0.0-0.0), "
            "hold 100.0 (100.0-100.0)",
            lines,
        )

    def test_per_round_counts_name_what_they_count(self) -> None:
        lines = self._lines()
        self.assertIn("  Tags per round (planned Shots): 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn("  Resupplies per round (planned): 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn("  Live captures per round: 0.0 +/- 0.0 (0.0-0.0)", lines)

    def test_live_captures_print_per_team(self) -> None:
        result = _probe_captures(
            [
                (_capturer("commander", "red"), 15),
                (_capturer("heavy", "red"), 15),
                (_capturer("commander", "blue"), 13),
            ],
            [(_capturer("commander", "red"), 15)],
        )
        self.assertIn(
            "Live captures per round: red 1.5 (1-2), blue 0.5 (0-1)",
            format_result(result),
        )

    def test_a_role_missing_from_a_seed_is_left_out_of_its_range(self) -> None:
        result = _probe_scripted(
            [_scripted(_tick(), points=100)],
            [
                _scripted(_tick(), points=300),
                _scripted(_tick(), role="medic", points=50),
            ],
        )
        self.assertIn("  Mean points: 50 +/- 0 (50-50)", format_result(result))


_TARGETS = {
    "per_role": {
        "scout": {
            "tags": {"mean": 36.42, "se": 0.9, "n": 656},
            "times_tagged": {"mean": 57.44, "se": 1.0, "n": 656},
            "active_share": {"mean": 0.55, "se": 0.01, "n": 656},
            "eliminated": {"mean": 0.34, "se": 0.02, "n": 656},
            "enemies_on_floor": {"mean": 5.47, "se": 0.04, "n": 328},
            # The file keeps both: the sim's shots fired are Tags plus misses, so
            # the like-for-like real figure is the one without Base zaps.
            "shots_fired": {"mean": 58.6, "se": 1.0, "n": 656},
            "shots_at_players": {"mean": 54.3, "se": 1.0, "n": 656},
        },
        "heavy": {"downs_given": {"mean": 43.48, "se": 1.0, "n": 328}},
    },
    "cadence": {
        "scout": {"median": 3.6, "bins": {"<=0.5": 0.27}, "n": 1000},
    },
    "who_tags_whom": {
        "commander": {
            "commander": 28.16,
            "heavy": 22.54,
            "scout": 34.77,
            "ammo": 15.91,
            "medic": 7.65,
        },
    },
    "who_downs_whom": {
        "heavy": {
            "commander": 22.95,
            "heavy": 16.63,
            "scout": 33.09,
            "ammo": 9.92,
            "medic": 4.37,
        },
    },
}


class TestFormatTagMeasures(SimpleTestCase):
    """CAL-02 (#567): the tag measures print as ``mean +/- se (min-max)``, the
    standard error over the player-rounds and the range across the seeds, and the
    real value beside them when targets are given."""

    def _result(self) -> ProbeResult:
        first = _scripted(_tick(), times_tagged=1, tags_made=30, eliminated_at=600)
        first.ticks_active = 900
        first.mode_ticks = {Mode.ATTACK: 900, Mode.CONTROL: 450}
        second = _scripted(_tick(), times_tagged=5, tags_made=10)
        second.ticks_active = 900
        second.mode_ticks = {Mode.ATTACK: 900, Mode.CONTROL: 450}
        third = _scripted(_tick(), times_tagged=9, tags_made=20, eliminated_at=1000)
        third.ticks_active = 900
        third.mode_ticks = {Mode.ATTACK: 1800}
        return _probe_scripted([first, second], [third])

    def test_a_measure_prints_its_player_round_error_and_its_seed_range(self) -> None:
        lines = format_result(self._result())
        # 1, 5 and 9 over three player-rounds: deviation 4 over root 3; the seeds
        # read 3.0 and 9.0.
        self.assertIn("  Times tagged per round: 5.0 +/- 2.3 (3.0-9.0)", lines)
        self.assertIn("  Shots fired per round: 20.0 +/- 5.8 (20.0-20.0)", lines)
        # MECH-23 (#606): the hiding-miss line is retired with the hiding miss.
        self.assertFalse(any("hiding target" in line for line in lines))
        self.assertIn("  Downs given per round: 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn("  Downs taken per round: 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn("  Active %: 50.0 +/- 0.0 (50.0-50.0)", lines)
        self.assertIn("  Tags per Active minute: 2.7 +/- 0.8 (2.7-2.7)", lines)
        self.assertIn("  Reaction shots per round: 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn("  Follow-up shots per round: 0.0 +/- 0.0 (0.0-0.0)", lines)
        self.assertIn(
            "  Enemies on the floor per Active roll: 0.0 +/- 0.0 (0.0-0.0)", lines
        )

    def test_mode_shares_over_the_round_print_beside_the_mode_shares(self) -> None:
        lines = format_result(self._result())
        self.assertIn(
            "  Mode % of round: attack 66.7 (50.0-100.0), control 16.7 (0.0-25.0)",
            lines,
        )

    def test_the_cadence_prints_its_median_and_bins(self) -> None:
        one = _scripted(_tick(), role="scout", team="red")
        other = _scripted(_tick(), role="scout", team="red")
        target = _scripted(_tick(), role="heavy", team="blue")
        lines = format_result(
            _probe_shots(
                [
                    (one, target, 0, "hit"),
                    (other, target, 1, "hit"),
                    (one, target, 3, "hit"),
                ]
            )
        )
        self.assertIn(
            "  Shot cadence, ticks: median 3.0 over 1 gaps; <=1t 0%, 2t 0%, 3-4t 100%, "
            "5-10t 0%, 11-20t 0%, 21-60t 0%, 61-120t 0%, 120t+ 0%",
            lines,
        )
        self.assertIn("  Shot cadence, ticks: none", lines)  # the Heavy never shot

    def test_without_targets_no_line_names_a_real_value(self) -> None:
        self.assertFalse(
            [line for line in format_result(self._result()) if "real" in line]
        )

    def test_with_targets_each_role_line_with_a_counterpart_prints_the_real_mean(
        self,
    ) -> None:
        lines = format_result(self._result(), targets=_TARGETS)
        # The existing lines keep their across-seed error and gain the real value.
        self.assertIn(
            "  Tags made per round: 20.0 +/- 0.0 (20.0-20.0) | real 36.4", lines
        )
        self.assertIn("  Eliminated %: 66.7 +/- 25.0 (50.0-100.0) | real 34.0", lines)
        self.assertIn(
            "  Times tagged per round: 5.0 +/- 2.3 (3.0-9.0) | real 57.4", lines
        )
        self.assertIn("  Active %: 50.0 +/- 0.0 (50.0-50.0) | real 55.0", lines)
        self.assertIn(
            "  Enemies on the floor per Active roll: 0.0 +/- 0.0 (0.0-0.0) | real 5.5",
            lines,
        )
        # Like for like: the sim's shots fired are Tags plus misses, so the real
        # figure is ``shots_at_players`` (no Base zaps), not ``shots_fired``.
        self.assertIn(
            "  Shots fired per round: 20.0 +/- 5.8 (20.0-20.0) | real 54.3", lines
        )
        # No real figure in the file for this metric: the line is as without targets.
        self.assertIn("  Downs given per round: 0.0 +/- 0.0 (0.0-0.0)", lines)

    def test_the_cadence_line_prints_the_real_median_in_ticks(self) -> None:
        one = _scripted(_tick(), role="scout", team="red")
        target = _scripted(_tick(), role="heavy", team="blue")
        result = _probe_shots([(one, target, 0, "hit"), (one, target, 3, "hit")])
        lines = format_result(result, targets=_TARGETS)
        # The file's median is in seconds; a tick is 0.5 s, so 3.6 s is 7.2 ticks.
        self.assertIn(
            "  Shot cadence, ticks: median 3.0 over 1 gaps; <=1t 0%, 2t 0%, 3-4t 100%, "
            "5-10t 0%, 11-20t 0%, 21-60t 0%, 61-120t 0%, 120t+ 0% "
            "| real median 7.2 ticks",
            lines,
        )
        # No real cadence for the Heavy in the file: its line is as without targets.
        self.assertIn("  Shot cadence, ticks: none", lines)
        self.assertFalse(
            [line for line in format_result(result) if "real median" in line]
        )

    def test_the_matrices_print_per_round_with_a_total_and_the_real_rows(self) -> None:
        commander = _scripted(_tick(), role="commander", team="red")
        scout = _scripted(_tick(), role="scout", team="blue")
        result = _probe_shots(
            [(commander, scout, 10, "hit"), (commander, scout, 12, "down")],
            [(commander, scout, 5, "hit")],
        )
        lines = format_result(result)
        header = lines.index(
            "Who tags whom per round, both teams (attacker row, defender column):"
        )
        self.assertEqual(
            lines[header + 1],
            "             commander     heavy     scout      ammo     medic     total",
        )
        self.assertEqual(
            lines[header + 2],
            "commander          0.0       0.0       1.5       0.0       0.0       1.5",
        )
        downs = lines.index(
            "Who Downs whom per round, both teams (attacker row, defender column):"
        )
        self.assertEqual(
            lines[downs + 2],
            "commander          0.0       0.0       0.5       0.0       0.0       0.5",
        )
        self.assertFalse([line for line in lines if line.startswith("  real")])

        with_real = format_result(result, targets=_TARGETS)
        header = with_real.index(
            "Who tags whom per round, both teams (attacker row, defender column):"
        )
        self.assertEqual(
            with_real[header + 3],
            "  real            28.2      22.5      34.8      15.9       7.7     109.0",
        )
        # A row with no real figures has no real line under it.
        self.assertEqual(with_real[header + 4][:5], "heavy")


class TestFormatCal03Measures(SimpleTestCase):
    """CAL-03a (#589): each new measure prints ``mean +/- se (min-max)`` per role,
    with the real figure beside it in a targets run."""

    def _result(self) -> ProbeResult:
        return _probe_scripted(
            [_scripted(_tick(), role="ammo", eliminated_at=500), _scripted(_tick())],
            [_scripted(_tick(), role="ammo"), _scripted(_tick())],
        )

    def test_every_role_prints_the_new_measures(self) -> None:
        lines = format_result(self._result())
        ammo = lines[lines.index("ammo") :]
        for text in (
            "  Survival % at minute 5: 50.0 +/- 50.0 (0.0-100.0)",
            "  Survival % at minute 11: 50.0 +/- 50.0 (0.0-100.0)",
            "  Minutes in play: 9.6 +/- 5.4 (4.2-15.0)",
            "  Tag Downs per minute in play: 0.00 +/- 0.00 (0.00-0.00)",
            "  Lives lost to Tags: 0.0 +/- 0.0 (0.0-0.0)",
            "  Lives lost to missiles: 0.0 +/- 0.0 (0.0-0.0)",
            "  Lives lost to nukes: 0.0 +/- 0.0 (0.0-0.0)",
            "  Life Resupplies received: 0.0 +/- 0.0 (0.0-0.0)",
            "  Doubles % of Resupplies received: 0.0 +/- 0.0 (0.0-0.0)",
            "  Hit ratio (Tags made / times tagged): 0.00 +/- 0.00 (0.00-0.00)",
            "  Shot-first % of Tag Downs: 0.0 +/- 0.0 (0.0-0.0)",
            "  Resupply visits per round: 0.0 +/- 0.0 (0.0-0.0)",
            "  Resupplies per visit: 0.00 +/- 0.00 (0.00-0.00)",
            "  Doubles per visit: 0.00 +/- 0.00 (0.00-0.00)",
            "  Gap to the next visit, s: none",
        ):
            with self.subTest(line=text):
                self.assertIn(text, ammo)
        self.assertIn("Tags per round, both teams: 0.0 +/- 0.0", lines)
        self.assertIn("Doubles % of all Resupplies received: 0.0 +/- 0.0", lines)
        self.assertFalse([line for line in lines if "real" in line])

    def test_a_targets_run_prints_the_real_figure_beside_each(self) -> None:
        lines = format_result(self._result(), targets=_TARGETS)
        ammo = lines[lines.index("ammo") : lines.index("scout")]
        for text in (
            "  Survival % at minute 5: 50.0 +/- 50.0 (0.0-100.0) | real 97.0",
            "  Survival % at minute 9: 50.0 +/- 50.0 (0.0-100.0) | real 80.0",
            "  Tag Downs per minute in play: 0.00 +/- 0.00 (0.00-0.00) | real 2.11",
            "  Life Resupplies received: 0.0 +/- 0.0 (0.0-0.0) | real 10.2",
            "  Hit ratio (Tags made / times tagged): 0.00 +/- 0.00 (0.00-0.00) "
            "| real 0.99",
            "  Shot-first % of Tag Downs: 0.0 +/- 0.0 (0.0-0.0) | real 19.0",
        ):
            with self.subTest(line=text):
                self.assertIn(text, ammo)
        # No real figure at minute 11, or for an Ammo's visits.
        self.assertIn("  Survival % at minute 11: 50.0 +/- 50.0 (0.0-100.0)", ammo)
        self.assertIn("  Resupply visits per round: 0.0 +/- 0.0 (0.0-0.0)", ammo)
        scout = lines[lines.index("scout") :]
        for text in (
            "  Doubles % of Resupplies received: 0.0 +/- 0.0 (0.0-0.0) | real 46.0",
            "  Resupply visits per round: 0.0 +/- 0.0 (0.0-0.0) | real 4.6",
            "  Resupplies per visit: 0.00 +/- 0.00 (0.00-0.00) | real 2.77",
            "  Doubles per visit: 0.00 +/- 0.00 (0.00-0.00) | real 0.87",
            "  Gap to the next visit, s: none | real 111",
        ):
            with self.subTest(line=text):
                self.assertIn(text, scout)
        self.assertIn("Tags per round, both teams: 0.0 +/- 0.0 | real 403.0", lines)
        self.assertIn(
            "Doubles % of all Resupplies received: 0.0 +/- 0.0 | real 32.1", lines
        )

    def test_the_elimination_tick_prints_the_real_minute_in_ticks(self) -> None:
        targets = {"per_role": {"ammo": {"elim_minute": {"mean": 9.7, "se": 0.3}}}}
        lines = format_result(self._result(), targets=targets)
        self.assertIn("  Elimination tick: 500 +/- 0 (500-500) | real 1164.0", lines)

    def test_a_visit_gap_prints_its_median_and_mean(self) -> None:
        from matches.sim_helpers.event_log import EventLog

        medic, scout = _capturer("medic", "red"), _resupplied()

        def play(sim) -> None:
            for tick in (100, 200, 400):
                EventLog().resupply_lives(medic, scout, tick)

        lines = format_result(_probe_round_of([medic, scout], play=play))
        self.assertIn(
            "  Gap to the next visit, s: median 75.0 (mean 75.0 +/- 25.0)", lines
        )


_HERE, _MEDIC_AT, _AMMO_AT = (0, 0), (10, 10), (10, 12)


def _visit_scene(
    sight: dict[str, set[str]] | None = None, size: int = 16
) -> tuple[PlayerState, PlayerState, PlayerState, list, MapContext]:
    """A Scout at ``_HERE`` at its visit share (a normal start), its Medic and Ammo
    off at their cells; nobody sees anybody unless *sight* says so."""
    scout = _player("scout", cell_row=_HERE[0], cell_col=_HERE[1])
    scout.final_lives = math.floor(support_survival.visit_share(scout) * 30)
    medic = _player("medic", cell_row=_MEDIC_AT[0], cell_col=_MEDIC_AT[1])
    ammo = _player("ammo", cell_row=_AMMO_AT[0], cell_col=_AMMO_AT[1])
    return scout, medic, ammo, [scout, medic, ammo], _grid_map(sight=sight, size=size)


class TestEngineVisitMeasures(SimpleTestCase):
    """CAL-04a (#599): the engine's own Resupply visits, read off
    ``resupply_visit.visit_step`` and ``resupply_visit.end_visit``."""

    def _visits(self, players: list, play) -> Any:
        return _probe_round_of(players, play=play).roles["scout"].engine_visits

    def test_starts_split_normal_and_critical_and_ends_by_reason(self) -> None:
        scout, _, _, everyone, ctx = _visit_scene()

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)  # normal start
            scout.final_lives, scout.final_shots = scout.max_lives, scout.max_shots
            resupply_visit.visit_step(scout, everyone, ctx, 101)  # ends satisfied
            scout.final_lives = 1
            resupply_visit.visit_step(scout, everyone, ctx, 400)  # critical start
            resupply_visit.end_open_visits(everyone, 1800)

        visits = self._visits(everyone, play)
        self.assertEqual(visits.normal_starts.mean, 1.0)
        self.assertEqual(visits.critical_starts.mean, 1.0)
        self.assertEqual(list(visits.end_share), list(get_args(VisitEnd)))
        # CAL-04b: a full pack ends "satisfied".
        self.assertEqual(visits.end_share["satisfied"].mean, 50.0)
        self.assertEqual(visits.end_share["round_end"].mean, 50.0)
        self.assertEqual(visits.end_share["timeout"].mean, 0.0)

    def test_an_arrival_with_both_supports_ready(self) -> None:
        scout, _, _, everyone, ctx = _visit_scene(
            _sight((_HERE, _MEDIC_AT), (_HERE, _AMMO_AT))
        )

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)

        visits = self._visits(everyone, play)
        self.assertEqual(visits.median_ticks_to_arrive, 0.0)
        self.assertEqual(visits.never_arrived.mean, 0.0)
        self.assertEqual(visits.ready_at_arrival.mean, 100.0)
        self.assertEqual(visits.supports_apart.mean, 0.0)

    def test_a_visit_that_never_arrives(self) -> None:
        scout, _, _, everyone, ctx = _visit_scene()

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)
            resupply_visit.end_open_visits(everyone, 1800)

        visits = self._visits(everyone, play)
        self.assertEqual(visits.never_arrived.mean, 100.0)
        self.assertIsNone(visits.median_ticks_to_arrive)

    def test_the_not_ready_causes_and_both_ready_later(self) -> None:
        # Start at 100 with no support in sight; the Medic steps into sight at 110
        # (arrival) with the Ammo Downed on (10, 13), out of sight. At 115 the Ammo
        # is Active on (10, 12), where the Scout sees it.
        scout, medic, ammo, everyone, ctx = _visit_scene(
            _sight((_HERE, _MEDIC_AT), (_HERE, _AMMO_AT))
        )
        medic.cell_col = 11
        ammo.cell_col = 13
        ammo.last_downed_time = 99

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)
            medic.cell_col = 10
            resupply_visit.visit_step(scout, everyone, ctx, 110)
            ammo.cell_col, ammo.last_downed_time = 12, None
            resupply_visit.visit_step(scout, everyone, ctx, 115)

        visits = self._visits(everyone, play)
        self.assertEqual(visits.ready_at_arrival.mean, 0.0)
        self.assertEqual(
            {cause: m.mean for cause, m in visits.not_ready_causes.items()},
            {
                "medic not Active": 0.0,
                "medic unseen": 0.0,
                "ammo not Active": 100.0,
                "ammo unseen": 0.0,
            },
        )
        self.assertEqual(visits.median_ticks_to_arrive, 10.0)
        self.assertEqual(visits.ready_later.mean, 100.0)

    def test_an_eliminated_support_is_not_active_and_an_active_one_unseen(
        self,
    ) -> None:
        # The Medic is Eliminated; the Ammo is left, Active and seeing the Scout.
        scout, medic, _, everyone, ctx = _visit_scene(_sight((_HERE, _AMMO_AT)))
        medic.final_lives = 0

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)

        visits = self._visits(everyone, play)
        causes = {cause: m.mean for cause, m in visits.not_ready_causes.items()}
        self.assertEqual(causes["medic not Active"], 100.0)
        self.assertEqual(causes["ammo unseen"], 0.0)
        self.assertEqual(visits.ready_at_arrival.mean, 0.0)
        self.assertEqual(visits.ready_later.mean, 0.0)

    def test_an_active_support_out_of_sight_is_unseen(self) -> None:
        scout, _, _, everyone, ctx = _visit_scene(_sight((_HERE, _MEDIC_AT)))

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)

        causes = {
            cause: m.mean
            for cause, m in self._visits(everyone, play).not_ready_causes.items()
        }
        self.assertEqual(causes["ammo unseen"], 100.0)
        self.assertEqual(causes["ammo not Active"], 0.0)

    def test_supports_more_than_leash_squares_apart_at_arrival(self) -> None:
        far = (10, 10 + support_survival.LEASH_SQUARES + 1)
        scout, _, ammo, everyone, ctx = _visit_scene(
            _sight((_HERE, _MEDIC_AT), (_HERE, far)), size=24
        )
        ammo.cell_row, ammo.cell_col = far

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)

        visits = self._visits(everyone, play)
        self.assertEqual(visits.ready_at_arrival.mean, 100.0)
        self.assertEqual(visits.supports_apart.mean, 100.0)

    def test_a_player_with_no_visit_has_no_start(self) -> None:
        scout, _, _, everyone, _ = _visit_scene()
        visits = self._visits(everyone, None)
        self.assertEqual(visits.normal_starts.mean, 0.0)
        self.assertEqual(visits.end_share["satisfied"].mean, 0.0)
        self.assertIsNone(visits.median_ticks_to_arrive)

    def test_the_visit_observers_are_put_back(self) -> None:
        _probe_round_of([_scripted(_tick())])
        self.assertEqual(resupply_visit.visit_step.__name__, "visit_step")
        self.assertEqual(resupply_visit.end_visit.__name__, "end_visit")
        self.assertEqual(BatchSimulator._complete_nuke.__name__, "_complete_nuke")


class TestSupportLivesByBand(SimpleTestCase):
    """CAL-04a (#599): the lives each player lost to Tags, missiles and nukes in
    the minute bands 0-5, 5-7, 7-9, 9-11 and 11-15."""

    def test_a_tag_down_lands_in_its_band(self) -> None:
        heavy = _scripted(_tick(), role="heavy", team="blue")
        medic = _scripted(_tick(), role="medic", team="red")
        result = _probe_shots(
            [(heavy, medic, 700, "down"), (heavy, medic, 1400, "hit")]
        )
        tag = result.roles["medic"].lives_by_band["tag"]
        self.assertEqual(list(tag), ["0-5", "5-7", "7-9", "9-11", "11-15"])
        self.assertEqual(
            {band: m.mean for band, m in tag.items() if m.mean}, {"5-7": 1.0}
        )

    def test_missile_and_nuke_lives_land_in_their_bands(self) -> None:
        commander = _capturer("commander", "red")
        ammo = _capturer("ammo", "blue")

        def play(sim) -> None:
            sim._complete_missile(commander, ammo, 900)
            sim._complete_nuke(commander, 1320, [ammo])

        result = _probe_round_of([commander, ammo], play=play)
        roles = result.roles["ammo"]
        missile = {
            b: m.mean for b, m in roles.lives_by_band["missile"].items() if m.mean
        }
        nuke = {b: m.mean for b, m in roles.lives_by_band["nuke"].items() if m.mean}
        self.assertEqual(missile, {"7-9": roles.lives_lost["missile"].mean})
        self.assertEqual(nuke, {"11-15": roles.lives_lost["nuke"].mean})
        self.assertGreater(roles.lives_lost["missile"].mean, 0.0)
        self.assertGreater(roles.lives_lost["nuke"].mean, 0.0)


class TestMedicAmmoDistance(SimpleTestCase):
    """CAL-04a (#599): the Chebyshev squares from an Active Ammo to its living
    Medic at each of its plans."""

    def _result(self) -> ProbeResult:
        ammo = _player("ammo", cell_row=0, cell_col=0)
        medic = _player("medic", cell_row=0, cell_col=4)

        def fake_plan(player, all_alive, tick, movement_ctx=None, **kwargs):
            return []

        def fake_round(self, red, blue, movement_ctx=None):
            # 10 squares is within reach, 11 beyond it.
            for tick, col in ((0, 4), (1, 10), (2, 11), (3, 30)):
                medic.cell_col = col
                if tick == 3:
                    ammo.last_downed_time = 3  # not Active: not counted
                entrypoints.plan_action(ammo, [ammo, medic], tick, None)
            return {}, [ammo, medic], []

        with patch.object(entrypoints, "plan_action", fake_plan):
            with patch.object(BatchSimulator, "_simulate_round", fake_round):
                return run_probe(None, [1])

    def test_the_median_and_the_share_above_leash_squares(self) -> None:
        ammo = self._result().roles["ammo"]
        self.assertEqual(ammo.medic_distance_median, 10.0)
        self.assertAlmostEqual(ammo.medic_distance_far.mean, 100 / 3)
        self.assertEqual(ammo.medic_distance_plans, 3)

    def test_a_medic_has_none(self) -> None:
        self.assertIsNone(self._result().roles["medic"].medic_distance_median)


class TestFormatCal04Measures(SimpleTestCase):
    """CAL-04a (#599): the new lines, after the CAL-03a ones."""

    def test_a_visitor_prints_the_engine_visit_lines(self) -> None:
        scout, _, _, everyone, ctx = _visit_scene(
            _sight((_HERE, _MEDIC_AT), (_HERE, _AMMO_AT))
        )

        def play(sim) -> None:
            resupply_visit.visit_step(scout, everyone, ctx, 100)
            resupply_visit.end_open_visits(everyone, 1800)

        lines = format_result(_probe_round_of(everyone, play=play))
        scout_lines = lines[lines.index("scout") :]
        for text in (
            "  Engine visit starts per round, normal: 1.0 +/- 0.0 (1.0-1.0)",
            "  Engine visit starts per round, critical: 0.0 +/- 0.0 (0.0-0.0)",
            "  Engine visit end %: satisfied 0.0 +/- 0.0, timeout 0.0 +/- 0.0, "
            "max 0.0 +/- 0.0, no_support 0.0 +/- 0.0, eliminated 0.0 +/- 0.0, "
            "round_end 100.0 +/- 0.0",
            "  Engine visit ticks to arrive: median 0.0",
            "  Engine visits never arriving %: 0.0 +/- 0.0 (0.0-0.0)",
            "  Arrivals with both supports ready %: 100.0 +/- 0.0 (100.0-100.0)",
            "  Not-ready arrival causes %: medic not Active 0.0 +/- 0.0, medic "
            "unseen 0.0 +/- 0.0, ammo not Active 0.0 +/- 0.0, ammo unseen 0.0 +/- 0.0",
            "  Arrivals with the supports more than 10 squares apart %: "
            "0.0 +/- 0.0 (0.0-0.0)",
            "  Arrivals with both supports ready later in the visit %: "
            "0.0 +/- 0.0 (0.0-0.0)",
        ):
            with self.subTest(line=text):
                self.assertIn(text, scout_lines)
        medic_lines = lines[lines.index("medic") : lines.index("scout")]
        self.assertFalse([line for line in medic_lines if "Engine visit" in line])

    def test_a_support_prints_lives_by_band_and_the_ammo_its_distance(self) -> None:
        lines = format_result(
            _probe_scripted(
                [_scripted(_tick(), role="ammo"), _scripted(_tick(), role="medic")]
            )
        )
        ammo = lines[lines.index("ammo") : lines.index("medic")]
        band = "0-5 0.0 +/- 0.0, 5-7 0.0 +/- 0.0, 7-9 0.0 +/- 0.0, 9-11 0.0 +/- 0.0, 11-15 0.0 +/- 0.0"
        for text in (
            f"  Lives lost to Tags by minute band: {band}",
            f"  Lives lost to missiles by minute band: {band}",
            f"  Lives lost to nukes by minute band: {band}",
            "  Medic-Ammo distance, squares: none",
        ):
            with self.subTest(line=text):
                self.assertIn(text, ammo)
        medic = lines[lines.index("medic") :]
        self.assertIn(f"  Lives lost to nukes by minute band: {band}", medic)
        self.assertFalse([line for line in medic if "Medic-Ammo" in line])

    def test_the_distance_prints_its_median_and_far_share(self) -> None:
        lines = format_result(TestMedicAmmoDistance()._result())
        self.assertIn(
            "  Medic-Ammo distance, squares: median 10.0 over 3 Active plans; more "
            "than 10: 33.3 +/- 0.0 %",
            lines,
        )


def _lock_cast() -> SimpleNamespace:
    """MECH-24c: a red Commander and Heavy with missiles; blue targets, two of
    them in the Reset window at their Lock ticks (Downed 8 ticks before: Taggable
    again, not yet Active)."""
    cast = SimpleNamespace(
        commander=_player("commander", "red", player_id=1, final_missiles=5),
        heavy=_player("heavy", "red", player_id=2, final_missiles=5),
        scout=_player("scout", "blue", player_id=3),
        medic=_player("medic", "blue", player_id=4, last_downed_time=92),
        ammo=_player("ammo", "blue", player_id=5),
        reset=_player("scout", "blue", player_id=6, last_downed_time=113),
        blue_heavy=_player("heavy", "blue", player_id=7),
    )
    cast.everyone = list(vars(cast).values())
    return cast


def _probe_locks(*rounds: tuple[list, Any]) -> ProbeResult:
    """Run the probe over hand-built Lock rounds, seeds 1 up: each round is
    ``(players, play)`` and ``play(sim, ctx)`` drives the engine's own Lock calls
    (the observers installed). A locked plan's Action is ``plans[(player, tick)]``
    in ``play``'s scope, read by the scripted ``plan_action`` below."""
    remaining = iter(rounds)
    scripted: dict[tuple[int, int], str] = {}

    def scripted_plan(player, all_alive, tick, movement_ctx=None, **kwargs):
        action = scripted.pop((id(player), tick), "only_move")
        player.last_chosen_action = action
        return [{"type": action, "actor": player}]

    def fake_round(self, red, blue, movement_ctx=None):
        players, play = next(remaining)
        if play is not None:
            play(self, RoundContext(), scripted)
        return {}, players, []

    with patch.object(entrypoints, "plan_action", scripted_plan):
        with patch.object(BatchSimulator, "_simulate_round", fake_round):
            return run_probe(None, range(1, len(rounds) + 1))


def _launch(sim, ctx: RoundContext, locker, tick: int) -> None:
    """The tick loop's launch: the Lock leaves ``ctx.missile_locks``, then the
    missile lands."""
    lock = ctx.missile_locks.pop(locker.player_id)
    sim._complete_missile(locker, lock.defender, tick, ctx)


class TestLockCounts(SimpleTestCase):
    """MECH-24c (#614): Locks and missiles per locker role, per round."""

    def test_locks_and_missiles_per_locker_role_per_round(self) -> None:
        one, two = _lock_cast(), _lock_cast()

        def first(sim, ctx, scripted) -> None:
            sim._start_missile_lock(one.commander, one.scout, 100, ctx=ctx)
            sim._start_missile_lock(one.heavy, one.ammo, 100, ctx=ctx)
            cancel_missile_lock(ctx, one.heavy, 101, "sight")
            _launch(sim, ctx, one.commander, 102)
            # Still open when the round ends: a Lock, no missile.
            sim._start_missile_lock(one.commander, one.ammo, 110, ctx=ctx)

        def second(sim, ctx, scripted) -> None:
            sim._start_missile_lock(two.heavy, two.scout, 100, ctx=ctx)
            _launch(sim, ctx, two.heavy, 102)

        locks = _probe_locks((one.everyone, first), (two.everyone, second)).locks
        self.assertEqual(locks.locks, {"commander": (2.0, 0.0), "heavy": (1.0, 1.0)})
        self.assertEqual(locks.missiles, {"commander": (1.0, 0.0), "heavy": (0.0, 1.0)})
        # Each round has one Commander and two Heavies (red and blue).
        self.assertEqual(
            locks.missiles_per_player,
            {"commander": (1.0, 0.0), "heavy": (0.0, 0.5)},
        )
        self.assertEqual(locks.all_locks, (3.0, 1.0))


def _every_ending(cast: SimpleNamespace):
    """One round in which eight Locks end once each way, and one stays open:

    1. Commander on the Scout (active) at 100, launched at 102: ``missile``.
    2. Heavy on the Medic (reset) at 100, dodged at 101: ``dodge``.
    3. Heavy on the Ammo (active) at 110, ``sight`` at 111.
    4. Commander on the Ammo (active) at 110, ``shot`` at 111.
    5. Commander on the blue Heavy (active) at 120, ``retarget`` at 121 by
    6. Commander on the Reset-window Scout (reset) at 121, ``down`` at 125.
    7. Heavy on the blue Heavy (active) at 130, ``out`` at 131.
    8. Heavy on the Scout (active again) at 140, open at the round's end.

    The locked plans: the Medic dodges at 101 (reset, its roll succeeds), the
    Scout tags at 101 (active), the Ammo dodges at 111 (active, both rolls fail),
    the Reset-window Scout dodges at 122 (its roll fails) and hides at 123. The
    blue Heavy's plan at 130 is not locked: the Heavy's Lock starts after it.
    """

    def play(sim, ctx, scripted) -> None:
        def plan(player, tick: int, action: str, lockers: tuple) -> None:
            scripted[(id(player), tick)] = action
            entrypoints.plan_action(player, cast.everyone, tick, lockers=lockers)

        def dodge(player, tick: int, draws: list[float]) -> None:
            with patch("random.random", side_effect=draws):
                entrypoints.resolve_dodge(player, ctx, tick)

        c, h = cast.commander, cast.heavy
        sim._start_missile_lock(c, cast.scout, 100, ctx=ctx)
        sim._start_missile_lock(h, cast.medic, 100, ctx=ctx)
        plan(cast.medic, 101, "dodge", (h,))
        plan(cast.scout, 101, "tag", (c,))
        dodge(cast.medic, 101, [0.0])
        _launch(sim, ctx, c, 102)
        sim._start_missile_lock(h, cast.ammo, 110, ctx=ctx)
        sim._start_missile_lock(c, cast.ammo, 110, ctx=ctx)
        plan(cast.ammo, 111, "dodge", (h, c))
        dodge(cast.ammo, 111, [0.99, 0.99])
        cancel_missile_lock(ctx, h, 111, "sight")
        cancel_missile_lock(ctx, c, 111, "shot")
        sim._start_missile_lock(c, cast.blue_heavy, 120, ctx=ctx)
        sim._start_missile_lock(c, cast.reset, 121, ctx=ctx)  # the retarget
        plan(cast.reset, 122, "dodge", (c,))
        dodge(cast.reset, 122, [0.99])
        plan(cast.reset, 123, "hide", (c,))
        cancel_missile_lock(ctx, c, 125, "down")
        plan(cast.blue_heavy, 130, "dodge", ())
        sim._start_missile_lock(h, cast.blue_heavy, 130, ctx=ctx)
        cancel_missile_lock(ctx, h, 131, "out")
        sim._start_missile_lock(h, cast.scout, 140, ctx=ctx)

    return play


def _flip_round(sim, ctx: RoundContext, cast: SimpleNamespace) -> None:
    """Three Board flips, driven through the engine's own verb and
    ``board_flip.end_flip`` (the observers installed):

    1. Red Medic, started 100, arrived 120, ``stayed`` at 241.
    2. Red Medic, started 300, ``down`` at 310 before arriving.
    3. Blue Medic, started 500, arrived 530, still open at the round's end.

    A pending flip (never started) ends ``eliminated``: not a flip."""
    red, blue = cast.red_medic, cast.blue_medic
    red.flip = Flip(from_cell=(1, 1), target=(9, 9), started=100, arrived=120)
    ctx.events.board_flip(red, 100, (9, 9))
    board_flip.end_flip(red, 241, "stayed")
    red.flip = Flip(from_cell=(1, 1), target=(8, 8), started=300)
    ctx.events.board_flip(red, 300, (8, 8))
    board_flip.end_flip(red, 310, "down")
    red.flip = Flip(from_cell=(1, 1))
    board_flip.end_flip(red, 400, "eliminated")
    blue.flip = Flip(from_cell=(2, 2), target=(7, 7), started=500, arrived=530)
    ctx.events.board_flip(blue, 500, (7, 7))


def _flip_cast() -> SimpleNamespace:
    cast = SimpleNamespace(
        red_medic=_player("medic", "red", player_id=1),
        blue_medic=_player("medic", "blue", player_id=2),
        scout=_player("scout", "red", player_id=3),
    )
    cast.everyone = list(vars(cast).values())
    return cast


class TestFlipMeasures(SimpleTestCase):
    """MECH-25b (#619): the Board flips, read off ``EventLog.board_flip`` and
    ``board_flip.end_flip``."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        one, two = _flip_cast(), _flip_cast()
        cls.flips = _probe_locks(
            (one.everyone, lambda sim, ctx, _: _flip_round(sim, ctx, one)),
            (two.everyone, None),
        ).flips

    def test_flips_per_medic_round_per_round(self) -> None:
        # Round 1: three flips over two Medics; round 2: none.
        self.assertEqual(self.flips.per_medic, (1.5, 0.0))

    def test_the_most_flips_by_one_medic_in_a_round(self) -> None:
        self.assertEqual(self.flips.most_per_medic, 2)

    def test_endings_are_a_share_of_started_flips(self) -> None:
        shares = {k: round(m.mean, 1) for k, m in self.flips.endings.items()}
        self.assertEqual(
            shares,
            {
                "down": 33.3,
                "eliminated": 0.0,
                "not_arrived": 0.0,
                "stayed": 33.3,
                "round_end": 33.3,
            },
        )

    def test_ticks_to_arrive_over_the_arrived_flips(self) -> None:
        self.assertEqual(self.flips.arrive_ticks, Measure(mean=25.0, se=5.0))
        self.assertEqual(self.flips.arrivals, 2)

    def test_the_observers_are_put_back(self) -> None:
        real_end, real_verb = board_flip.end_flip, EventLog.board_flip
        _probe_locks((_flip_cast().everyone, None))
        self.assertIs(board_flip.end_flip, real_end)
        self.assertIs(EventLog.board_flip, real_verb)

    def test_the_block_prints(self) -> None:
        # A run with no flip still prints the block (a baseline reads 0).
        lines = "\n".join(format_result(_probe_locks((_flip_cast().everyone, None))))
        self.assertIn("  Flips per Medic-round: 0.00 +/- 0.00 (0.00-0.00)", lines)
        lines = "\n".join(
            format_result(
                _probe_locks(
                    (
                        (cast := _flip_cast()).everyone,
                        lambda sim, ctx, _: _flip_round(sim, ctx, cast),
                    )
                )
            )
        )
        self.assertIn("Board flips (MECH-25):", lines)
        self.assertIn("  Flips per Medic-round: 1.50 +/- 0.00 (1.50-1.50)", lines)
        self.assertIn("  Most flips by one Medic in a round: 2", lines)
        self.assertIn(
            "  Flip endings %: down 33.3 +/- 0.0, eliminated 0.0 +/- 0.0, "
            "not_arrived 0.0 +/- 0.0, stayed 33.3 +/- 0.0, round_end 33.3 +/- 0.0",
            lines,
        )
        self.assertIn("  Ticks from start to arrival: 25.0 +/- 5.0 over 2", lines)


def _base_run_cast() -> SimpleNamespace:
    """MECH-26c: red Commander, Medic and Ammo; blue Medic and Ammo. The red
    pair stand in sight of each other at (2, 0) and (2, 2)."""
    cast = SimpleNamespace(
        commander=_player("commander", "red", player_id=1),
        red_medic=_player("medic", "red", player_id=2, cell_row=2, cell_col=0),
        red_ammo=_player("ammo", "red", player_id=3, cell_row=2, cell_col=2),
        blue_medic=_player("medic", "blue", player_id=4),
        blue_ammo=_player("ammo", "blue", player_id=5),
    )
    cast.everyone = list(vars(cast).values())
    return cast


def _start(ctx: RoundContext, player, tick: int, **fields: Any) -> BaseRun:
    """A run on *player* and its start row, through the engine's own verb."""
    run = BaseRun(started=tick, events=ctx.events, **fields)
    player.base_run = run
    ctx.events.base_run(player, tick, "start", run.trigger, run.bases)
    return run


def _base_run_round(sim, ctx: RoundContext, cast: SimpleNamespace) -> None:
    """One round of five runs, driven through the observed calls:

    1. Red nuke fired 100, detonated 110. The red Medic leads a pair run
       (staged 108): its pre-run draw at 104 lands (Ammo tags Medic), it
       captures at 115 (leg 5 ticks), its return draw at 140 is nothing, and
       it is Downed on the return at 150.
    2. The red Ammo follows it, captures at 125, ends ``partner_down`` at 151.
    3. The blue Medic's streak run from 300 captures at 310 (leg 10 ticks) and
       is Downed at 320.
    4. Blue nuke fired 400, never detonated. The lone blue Ammo (not staged)
       is Downed in the fuse at 405.
    5. Red's second nuke fired 690, detonated 700, followed by no capture; the
       red Medic's streak run from 600 is open at the round's end.
    """
    c = cast
    sight = RoundContext(
        events=ctx.events,
        movement_ctx=_grid_map(sight=_sight(((2, 0), (2, 2)))),
    )
    reds = [c.commander, c.red_medic, c.red_ammo]
    entrypoints.start_on_nuke_fire(c.commander, reds, 100, 110, ctx)
    lead = _start(
        ctx,
        c.red_medic,
        100,
        trigger="nuke",
        bases=["blue"],
        leg_started=110,
        detonation=110,
        staging=(2, 0),
        staged_at=108,
        partner=c.red_ammo,
    )
    _start(
        ctx,
        c.red_ammo,
        100,
        trigger="nuke",
        bases=[],
        detonation=110,
        follow=c.red_medic,
        lead=lead,
    )
    with patch("random.random", return_value=0.5):
        base_run._pair_draw(c.red_medic, c.red_ammo, 104, sight)
    sim._complete_nuke(c.commander, 110, [], ctx)
    sim._capture_base(c.red_medic, 14, ctx, 115)
    sim._capture_base(c.red_ammo, 15, ctx, 125)
    lead.returning_to, lead.return_started = (0, 0), 140
    with patch("random.random", return_value=0.9):
        base_run._pair_draw(c.red_medic, c.red_ammo, 140, sight)
    base_run.end_base_run(c.red_medic, 150, "down")
    base_run.end_base_run(c.red_ammo, 151, "partner_down")
    _start(ctx, c.blue_medic, 300, trigger="streak", bases=["red"], leg_started=300)
    sim._capture_base(c.blue_medic, 13, ctx, 310)
    base_run.end_base_run(c.blue_medic, 320, "down")
    blues = [c.blue_medic, c.blue_ammo]
    entrypoints.start_on_nuke_fire(c.blue_medic, blues, 400, 410, ctx)
    _start(
        ctx,
        c.blue_ammo,
        400,
        trigger="nuke",
        bases=["red"],
        leg_started=410,
        detonation=410,
        staging=(5, 5),
    )
    base_run.end_base_run(c.blue_ammo, 405, "down")
    _start(ctx, c.red_medic, 600, trigger="streak", bases=["neutral_1"])
    entrypoints.start_on_nuke_fire(c.commander, reds, 690, 700, ctx)
    sim._complete_nuke(c.commander, 700, [], ctx)


class TestBaseRunMeasures(SimpleTestCase):
    """MECH-26c (#626): the Base runs, read off ``EventLog.base_run``,
    ``base_run.end_base_run``, the capture, the fired nuke and its detonation,
    the pair draws and the Resupply rows. Round 2 plays nothing."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        one, two = _base_run_cast(), _base_run_cast()
        cls.result = _probe_locks(
            (one.everyone, lambda sim, ctx, _: _base_run_round(sim, ctx, one)),
            (two.everyone, None),
        )
        cls.runs = cls.result.base_runs

    def test_runs_per_support_round_by_trigger_and_role(self) -> None:
        # Two Medics and two Ammos a round.
        self.assertEqual(
            self.runs.runs_per_support,
            {
                "nuke medic": (0.5, 0.0),
                "nuke ammo": (1.0, 0.0),
                "streak medic": (1.0, 0.0),
                "streak ammo": (0.0, 0.0),
                "own medic": (0.0, 0.0),
                "own ammo": (0.0, 0.0),
            },
        )

    def test_bases_taken_per_run(self) -> None:
        # Captures while running: 1, 1, 1, 0, 0.
        self.assertEqual(self.runs.runs, 5)
        self.assertAlmostEqual(self.runs.taken_per_run.mean, 0.6)

    def test_nukes_followed_by_a_support_capture(self) -> None:
        # Red's first detonation (110) is followed at 115; its second is not;
        # blue's nuke never detonated. Round 2 has no nuke.
        self.assertEqual(self.runs.nukes, 2)
        self.assertEqual(self.runs.nukes_followed, Measure(50.0, 0.0))
        self.assertEqual(self.runs.nukes_followed_pooled, Measure(50.0, 0.0))

    def test_support_captures_near_an_allied_detonation_by_role(self) -> None:
        near = self.runs.near_nuke_captures
        self.assertEqual(self.runs.support_captures, {"medic": 2, "ammo": 1})
        self.assertEqual(round(near["medic"].mean, 1), 50.0)
        self.assertEqual(round(near["ammo"].mean, 1), 100.0)

    def test_endings_with_round_end(self) -> None:
        shares = {k: round(m.mean, 1) for k, m in self.runs.endings.items()}
        self.assertEqual(
            shares,
            {
                "down": 60.0,
                "eliminated": 0.0,
                "not_arrived": 0.0,
                "nuke_cancelled": 0.0,
                "partner_down": 20.0,
                "stayed": 0.0,
                "returned": 0.0,
                "round_end": 20.0,
            },
        )

    def test_downs_by_phase(self) -> None:
        # Of 3 nuke runs: one Downed in the fuse, one on the return; of 2
        # streak runs, one Downed.
        shares = {k: round(m.mean, 1) for k, m in self.runs.downs_by_phase.items()}
        self.assertEqual(
            shares,
            {
                "fuse": 33.3,
                "window": 0.0,
                "outbound": 0.0,
                "return": 33.3,
                "streak": 50.0,
                "own": 0.0,
            },
        )

    def test_the_pair_draws(self) -> None:
        self.assertEqual(
            self.runs.draws,
            {
                "pre": {"ammo_to_medic": 1, "mutual": 0, "nothing": 0, "skipped": 0},
                "return": {"ammo_to_medic": 0, "mutual": 0, "nothing": 1, "skipped": 0},
            },
        )

    def test_resupplies_near_a_nuke_per_team_round(self) -> None:
        # The pre-run draw's Resupply at 104, in red's 100-130 window.
        self.assertEqual(self.runs.resupplies_near_nuke, (0.5, 0.0))

    def test_ticks_per_leg(self) -> None:
        self.assertEqual(self.runs.legs, 2)
        self.assertEqual(self.runs.leg_ticks.mean, 7.5)
        self.assertEqual(self.runs.leg_median, 7.5)

    def test_staging_reached_by_detonation(self) -> None:
        # Two leader nuke runs (the red Medic, the lone blue Ammo); one staged.
        self.assertEqual(self.runs.staging_runs, 2)
        self.assertEqual(self.runs.staging_reach, Measure(50.0, 0.0))

    def test_the_observers_are_put_back(self) -> None:
        real = (
            EventLog.base_run,
            base_run.end_base_run,
            base_run._pair_draw,
            entrypoints.start_on_nuke_fire,
        )
        _probe_locks((_base_run_cast().everyone, None))
        self.assertEqual(
            (
                EventLog.base_run,
                base_run.end_base_run,
                base_run._pair_draw,
                entrypoints.start_on_nuke_fire,
            ),
            real,
        )

    def test_the_real_shares_print_only_with_targets(self) -> None:
        lines = "\n".join(format_result(self.result))
        self.assertIn(
            "  Support captures within 20 ticks of an allied detonation %, medic: "
            "50.0 +/- 0.0 over 2\n",
            lines,
        )

    def test_the_block_prints(self) -> None:
        lines = "\n".join(format_result(self.result, targets={}))
        self.assertIn("Base runs (MECH-26):", lines)
        for expected in (
            "  Runs per support-round, nuke medic: 0.25 +/- 0.25 (0.00-0.50)",
            "  Runs per support-round, nuke ammo: 0.50 +/- 0.50 (0.00-1.00)",
            "  Runs per support-round, streak medic: 0.50 +/- 0.50 (0.00-1.00)",
            "  Runs per support-round, streak ammo: 0.00 +/- 0.00 (0.00-0.00)",
            "  Bases taken per run: 0.60 +/- 0.24 over 5 runs",
            "  Live captures per support-round: medic 0.50, ammo 0.25",
            "  Allied nukes followed by a support live capture within 60 ticks %: "
            "50.0 +/- 0.0 over 1 rounds; pooled 50.0 +/- 0.0 over 2 nukes",
            "  Support captures within 20 ticks of an allied detonation %, medic: "
            "50.0 +/- 0.0 over 2 | real 23",
            "  Support captures within 20 ticks of an allied detonation %, ammo: "
            "100.0 +/- 0.0 over 1 | real 15",
            "  Run endings %: down 60.0 +/- 0.0, eliminated 0.0 +/- 0.0, "
            "not_arrived 0.0 +/- 0.0, nuke_cancelled 0.0 +/- 0.0, "
            "partner_down 20.0 +/- 0.0, stayed 0.0 +/- 0.0, returned 0.0 +/- 0.0, "
            "round_end 20.0 +/- 0.0",
            "  Downs by phase % (of nuke runs; streak: of streak runs): fuse 33.3 "
            "+/- 0.0, window 0.0 +/- 0.0, outbound 0.0 +/- 0.0, return 33.3 +/- "
            "0.0, streak 50.0 +/- 0.0",
            "  Pre-run draws: Ammo tags Medic 1, Mutual 0, nothing 0, skipped 0",
            "  Return draws: Ammo tags Medic 0, Mutual 0, nothing 1, skipped 0",
            "  Resupplies from fire to detonation + 20 ticks per team-round: "
            "0.25 +/- 0.25 (0.00-0.50)",
            "  Ticks per leg: 7.5 +/- 2.5, median 7.5 over 2 legs",
            "  Staging reached by detonation %: 50.0 +/- 0.0 over 2 leader nuke runs",
        ):
            self.assertIn(expected, lines)

    def test_a_round_with_no_run_prints_the_block(self) -> None:
        lines = "\n".join(
            format_result(_probe_locks((_base_run_cast().everyone, None)))
        )
        self.assertIn("  Bases taken per run: 0.00 +/- 0.00 over 0 runs", lines)
        self.assertIn("  Ticks per leg: 0.0 +/- 0.0, median - over 0 legs", lines)


class TestLockConversion(SimpleTestCase):
    """MECH-24c (#614): missiles over Locks, pooled and by the target's state at
    the Lock start, and the share of Locks on each state."""

    def test_conversion_and_the_share_of_locks_by_target_state(self) -> None:
        cast = _lock_cast()
        locks = _probe_locks((cast.everyone, _every_ending(cast))).locks
        self.assertEqual(locks.all_locks, (8.0,))
        self.assertEqual(
            {scope: round(m.mean, 6) for scope, m in locks.conversion.items()},
            {"all": 12.5, "active": round(100 / 6, 6), "reset": 0.0},
        )
        self.assertEqual(
            {state: m.mean for state, m in locks.state_share.items()},
            {"active": 75.0, "reset": 25.0},
        )

    def test_lock_endings_by_reason_pooled_and_by_target_state(self) -> None:
        cast = _lock_cast()
        endings = _probe_locks((cast.everyone, _every_ending(cast))).locks.endings

        def means(scope: str) -> dict[str, float]:
            return {end: round(m.mean, 6) for end, m in endings[scope].items()}

        sixth = round(100 / 6, 6)
        self.assertEqual(
            means("all"),
            {
                end: 12.5
                for end in (
                    "missile",
                    "sight",
                    "dodge",
                    "shot",
                    "retarget",
                    "down",
                    "out",
                    "open",
                )
            },
        )
        self.assertEqual(
            means("active"),
            {
                "missile": sixth,
                "sight": sixth,
                "dodge": 0.0,
                "shot": sixth,
                "retarget": sixth,
                "down": 0.0,
                "out": sixth,
                "open": sixth,
            },
        )
        self.assertEqual(
            {end: m for end, m in means("reset").items() if m},
            {"dodge": 50.0, "down": 50.0},
        )

    def test_dodge_pick_and_success_by_target_state(self) -> None:
        cast = _lock_cast()
        locks = _probe_locks((cast.everyone, _every_ending(cast))).locks
        # Locked plans: reset 3 (two dodges), active 2 (one dodge); the blue
        # Heavy's unlocked dodge at 130 is not one.
        self.assertEqual(locks.locked_plans, {"active": 2, "reset": 3})
        self.assertEqual(
            {state: round(m.mean, 6) for state, m in locks.dodge_pick.items()},
            {"active": 50.0, "reset": round(200 / 3, 6)},
        )
        # Rolls: reset 2 (one success), active 2 (the Ammo's two Locks, none).
        self.assertEqual(locks.dodge_rolls, {"active": 2, "reset": 2})
        self.assertEqual(
            {state: m.mean for state, m in locks.dodge_success.items()},
            {"active": 0.0, "reset": 50.0},
        )

    def test_the_lock_observers_are_put_back(self) -> None:
        cast = _lock_cast()
        _probe_locks((cast.everyone, _every_ending(cast)))
        self.assertEqual(
            entrypoints._start_missile_lock_shared.__name__, "start_missile_lock"
        )
        self.assertEqual(entrypoints.resolve_dodge.__name__, "resolve_dodge")
        self.assertEqual(EventLog.lock_cancelled.__name__, "lock_cancelled")

    def test_a_round_with_no_lock_converts_nothing(self) -> None:
        locks = _probe_locks((_lock_cast().everyone, None)).locks
        self.assertEqual(locks.conversion["all"], Measure(0.0, 0.0))
        self.assertEqual(locks.state_share["reset"], Measure(0.0, 0.0))


class TestFormatLocks(SimpleTestCase):
    """MECH-24c (#614): the ``locks`` block, after the existing lines."""

    def _result(self) -> ProbeResult:
        one, two = _lock_cast(), _lock_cast()
        return _probe_locks((one.everyone, _every_ending(one)), (two.everyone, None))

    def test_the_block_prints_after_the_existing_lines(self) -> None:
        lines = format_result(self._result())
        start = lines.index("Missile Locks per round, both teams:")
        self.assertTrue(lines[start - 1].startswith("Per seed: "))
        block = lines[start:]
        for text in (
            # Two rounds, 8 Locks and none: standard error 4 over the rounds.
            "  Locks, every locker: 4.0 +/- 4.0 (0.0-8.0)",
            "  commander Locks: 2.0 +/- 2.0 (0.0-4.0)",
            "  commander missiles: 0.5 +/- 0.5 (0.0-1.0)",
            "  commander missiles per player-round: 0.50 +/- 0.50 (0.00-1.00)",
            "  heavy Locks: 2.0 +/- 2.0 (0.0-4.0)",
            "  heavy missiles: 0.0 +/- 0.0 (0.0-0.0)",
            "  heavy missiles per player-round: 0.00 +/- 0.00 (0.00-0.00)",
            "  Conversion % (missiles / Locks): 12.5 +/- 0.0",
            "  Conversion % on an active target: 16.7 +/- 0.0",
            "  Conversion % on a reset target: 0.0 +/- 0.0",
            "  Locks on an active target %: 75.0 +/- 0.0",
            "  Locks on a reset target %: 25.0 +/- 0.0",
            "  Lock endings %, all: missile 12.5 +/- 0.0, sight 12.5 +/- 0.0, "
            "dodge 12.5 +/- 0.0, shot 12.5 +/- 0.0, retarget 12.5 +/- 0.0, "
            "down 12.5 +/- 0.0, out 12.5 +/- 0.0, open 12.5 +/- 0.0",
            "  Lock endings %, reset: missile 0.0 +/- 0.0, sight 0.0 +/- 0.0, "
            "dodge 50.0 +/- 0.0, shot 0.0 +/- 0.0, retarget 0.0 +/- 0.0, "
            "down 50.0 +/- 0.0, out 0.0 +/- 0.0, open 0.0 +/- 0.0",
            "  Dodge pick % (dodge plans / locked plans), active: 50.0 +/- 0.0 "
            "over 2 plans",
            "  Dodge pick % (dodge plans / locked plans), reset: 66.7 +/- 0.0 "
            "over 3 plans",
            "  Dodge success % (successful rolls / rolls), active: 0.0 +/- 0.0 "
            "over 2 rolls",
            "  Dodge success % (successful rolls / rolls), reset: 50.0 +/- 0.0 "
            "over 2 rolls",
        ):
            with self.subTest(line=text):
                self.assertIn(text, block)
        self.assertTrue(
            any(line.startswith("  Lock endings %, active: ") for line in block)
        )
        self.assertFalse([line for line in block if "real" in line])

    def test_a_targets_run_prints_the_real_figures_beside_them(self) -> None:
        block = format_result(self._result(), targets=_TARGETS)
        block = block[block.index("Missile Locks per round, both teams:") :]
        for text in (
            "  Locks, every locker: 4.0 +/- 4.0 (0.0-8.0) | real 15.9",
            "  commander missiles per player-round: 0.50 +/- 0.50 (0.00-1.00) "
            "| real 2.47",
            "  heavy missiles per player-round: 0.00 +/- 0.00 (0.00-0.00) "
            "| real 1.76",
            "  Conversion % (missiles / Locks): 12.5 +/- 0.0 | real 53",
            "  Conversion % on an active target: 16.7 +/- 0.0 | real 23",
            "  Conversion % on a reset target: 0.0 +/- 0.0 | real 65",
            "  Locks on a reset target %: 25.0 +/- 0.0 | real 69",
        ):
            with self.subTest(line=text):
                self.assertIn(text, block)
        # No real figure for these: printed as without targets.
        self.assertIn("  commander Locks: 2.0 +/- 2.0 (0.0-4.0)", block)
        self.assertIn("  Locks on an active target %: 75.0 +/- 0.0", block)

    def test_a_result_with_no_round_prints_no_block(self) -> None:
        result = ProbeResult(
            roles={},
            sharing_by_seed={1: 0.1},
            by_seed={},
            team_captures_by_seed={1: {"red": 0, "blue": 0}},
        )
        self.assertNotIn("Missile Locks per round, both teams:", format_result(result))


class TestCalibrationLineups(SimpleTestCase):
    """CAL-02 (#567): the Test games' rosters, built as the Calibration harness does."""

    def test_each_used_test_game_gives_a_red_and_a_blue_roster_in_position_order(
        self,
    ) -> None:
        lineups = calibration_lineups(limit=2)
        self.assertEqual(len(lineups), 2)
        for red, blue in lineups:
            for roster in (red, blue):
                self.assertEqual(
                    [role for role, _ in roster],
                    ["commander", "heavy", "scout", "scout", "ammo", "medic"],
                )
            self.assertNotEqual([p.id for _, p in red], [p.id for _, p in blue])

    def test_every_used_test_game_by_default(self) -> None:
        self.assertEqual(len(calibration_lineups()), 128)


class TestProbeSeeds(SimpleTestCase):
    def test_one_63_bit_seed_per_game_from_the_master_seed(self) -> None:
        seeds = probe_seeds(42, 3)
        self.assertEqual(len(set(seeds)), 3)
        self.assertEqual(seeds, probe_seeds(42, 3))
        self.assertNotEqual(seeds, probe_seeds(43, 3))
        self.assertTrue(all(0 <= seed < 2**63 for seed in seeds))


class TestLineupsProbe(TestCase):
    """CAL-02 (#567): two Test games, in this process and across two workers."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.movement_ctx, _ = load_map_context(load_map_fixture(_SYRACUSE))

    def test_serial_and_two_workers_give_the_same_result(self) -> None:
        lineups = calibration_lineups(limit=2)
        seeds = probe_seeds(42, 2)
        serial = run_probe(self.movement_ctx, seeds, lineups=lineups, workers=1)
        parallel = run_probe(self.movement_ctx, seeds, lineups=lineups, workers=2)
        self.assertEqual(serial, parallel)
        self.assertEqual(list(serial.by_seed), seeds)
        self.assertEqual(set(serial.roles), _ROLES)
        self.assertGreater(serial.roles["commander"].times_tagged.mean, 0.0)
        self.assertGreater(serial.roles["commander"].shots_fired.mean, 0.0)
        self.assertGreater(serial.who_tags_whom["commander"]["scout"], 0.0)
        self.assertIsNotNone(serial.roles["commander"].cadence.median)
        # CAL-03a: the new measures come through the workers too.
        self.assertGreater(serial.round_tags.mean, 0.0)
        self.assertGreater(serial.roles["ammo"].life_resupplies.mean, 0.0)
        self.assertGreater(serial.roles["commander"].visits.per_round.mean, 0.0)
        # CAL-04a: and the engine visit, lives-by-band and distance tallies.
        engine = serial.roles["commander"].engine_visits
        self.assertGreater(engine.normal_starts.mean + engine.critical_starts.mean, 0)
        self.assertIsNotNone(engine.median_ticks_to_arrive)
        self.assertIsNotNone(serial.roles["ammo"].medic_distance_median)
        self.assertGreater(
            sum(m.mean for m in serial.roles["medic"].lives_by_band["tag"].values()),
            0.0,
        )
        # MECH-24c: the Lock tallies ride the per-round tally through the merge.
        self.assertEqual(len(serial.locks.all_locks), 2)
        self.assertGreater(sum(serial.locks.all_locks), 0.0)
        self.assertGreater(sum(serial.locks.locked_plans.values()), 0)
        self.assertGreater(sum(serial.locks.dodge_rolls.values()), 0)


class TestRoundProbeCommand(TestCase):
    def test_the_test_lineups_print_with_the_real_values(self) -> None:
        out = StringIO()
        call_command("round_probe", "--lineups", "test", "--games", "1", stdout=out)
        output = out.getvalue()
        for text in (
            "Times tagged per round",
            "| real",
            "Who tags whom per round",
            "Who Downs whom per round",
            "  real",
            "Shot cadence, ticks",
            # CAL-03a: the new measures, with the real figures beside them.
            "Survival % at minute 7",
            "Hit ratio (Tags made / times tagged)",
            "Resupply visits per round",
            "Tags per round, both teams",
            "| real 403.0",
            "| real 32.1",
            # CAL-04a: the engine's own visits and the support measures.
            "Engine visit starts per round, normal",
            "Engine visit end %",
            "Arrivals with both supports ready %",
            "Not-ready arrival causes %",
            "Lives lost to missiles by minute band",
            "Medic-Ammo distance, squares: median",
            # MECH-24c: the locks block, with its real figures.
            "Missile Locks per round, both teams:",
            "| real 15.9",
            "| real 2.47",
            "Lock endings %, reset:",
            "Dodge success % (successful rolls / rolls), reset:",
        ):
            self.assertIn(text, output)
        self.assertTrue(output.isascii())

    def test_progress_reports_each_round_on_stderr(self) -> None:
        # MECH-25 retro: a 30-minute probe printed nothing until it ended.
        out, err = StringIO(), StringIO()
        call_command(
            "round_probe", "--seeds", "2", "--progress", stdout=out, stderr=err
        )
        self.assertEqual(err.getvalue().splitlines(), ["round 1/2", "round 2/2"])
        self.assertNotIn("round 1/2", out.getvalue())

    def test_the_command_line_refuses_while_a_heavy_run_holds_the_lock(self) -> None:
        # MECH-26 retro: a suite and a 128-game probe overlapped.
        import json
        import os
        import tempfile

        from laserforce_simulator import heavy_lock
        from matches.management.commands.round_probe import Command

        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "heavy.lock"
            held = {"pid": os.getpid(), "label": "run_suite [sqlite @abc]"}
            lock.write_text(json.dumps(held))
            err = StringIO()
            with patch.object(heavy_lock, "LOCK_PATH", lock), patch(
                "matches.round_probe.run_probe"
            ) as run:
                with self.assertRaises(SystemExit) as exited:
                    Command(stdout=StringIO(), stderr=err).run_from_argv(
                        ["manage.py", "round_probe", "--seeds", "1"]
                    )
            self.assertEqual(exited.exception.code, 3)
            self.assertIn("run_suite [sqlite @abc]", err.getvalue())
            run.assert_not_called()

    def test_no_progress_without_the_flag(self) -> None:
        err = StringIO()
        call_command("round_probe", "--seeds", "1", stdout=StringIO(), stderr=err)
        self.assertEqual(err.getvalue(), "")

    def test_an_unknown_lineup_set_is_refused(self) -> None:
        with self.assertRaisesMessage(CommandError, "bogus"):
            call_command("round_probe", "--lineups", "bogus", stdout=StringIO())

    def test_a_worker_count_below_one_is_refused(self) -> None:
        with self.assertRaisesMessage(CommandError, "--workers"):
            call_command("round_probe", "--workers", "0", stdout=StringIO())

    def test_a_missing_targets_file_is_named(self) -> None:
        with self.assertRaisesMessage(CommandError, "no_such_targets.json"):
            call_command(
                "round_probe",
                "--seeds",
                "1",
                "--targets",
                "no_such_targets.json",
                stdout=StringIO(),
            )

    def test_it_prints_the_measures_and_writes_nothing(self) -> None:
        maps, teams, players = (
            ArenaMap.objects.count(),
            Team.objects.count(),
            Player.objects.count(),
        )
        out = StringIO()

        call_command("round_probe", "--seeds", "1", stdout=out)

        output = out.getvalue()
        for text in (
            "commander",
            "enemy Medic/Ammo",
            "own Heavy",
            "Goal sharing",
            "Action %",
            "Empty rolls %",
            "Still %",
            "Hold run, ticks",
            "Tags per round",
            "Tags made per round",
            "Eliminated %",
            "Resupplies per round",
            "Live captures per round: red",
        ):
            self.assertIn(text, output)
        self.assertTrue(output.isascii())
        self.assertEqual(ArenaMap.objects.count(), maps)
        self.assertEqual(Team.objects.count(), teams)
        self.assertEqual(Player.objects.count(), players)

    def test_a_seed_count_below_one_is_refused(self) -> None:
        with self.assertRaisesMessage(CommandError, "--seeds"):
            call_command("round_probe", "--seeds", "0", stdout=StringIO())

    def test_a_missing_fixture_is_named(self) -> None:
        with self.assertRaisesMessage(CommandError, "no_such_map.json"):
            call_command(
                "round_probe",
                "--seeds",
                "1",
                "--map-fixture",
                "no_such_map.json",
                stdout=StringIO(),
            )
