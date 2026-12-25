"""LG-02a — Pure-unit tests for ``matches/bracket.py``.

No DB, no Django imports in the assertion path. The seam contract is locked
at ``.claude/worktrees/lg-02a-seam-contract.md`` (§2). Mirrors the LG-01
``test_standings.py`` / ``test_schedule_generator.py`` precedent — pure
``SimpleTestCase`` with hand-crafted inputs, plus the
``TestNoDjangoImportsLeaked`` subprocess fresh-import check.

The pure module owns bracket STRUCTURE + Seeding + bye placement + tie-break
math. Frozen import allowlist: ``dataclasses`` / ``typing`` / ``math`` /
``collections`` — NO Django, NO ORM, NO ``random``, NO ``datetime``.

These assertions WILL fail until the Code agent lands ``matches/bracket.py``
(the module does not yet exist); that is expected for the parallel build.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from matches.bracket import (
    BracketNodeSpec,
    ParticipantSpec,
    advance_winner,
    break_tie,
    build_bracket,
    default_seed_order,
    find_next_node,
    resolve_bye_chain,
    stage_progress,
)
from laserforce_simulator.testing import run_project_python

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _participants(n: int) -> list[ParticipantSpec]:
    """``n`` participants, Bracket seed 1..n, team_id = 100 + seed."""
    return [ParticipantSpec(team_id=100 + s, seed=s) for s in range(1, n + 1)]


def _node_dict(
    *,
    bracket_round: int,
    position: int,
    team_a_id: int | None = None,
    team_b_id: int | None = None,
    seed_a: int | None = None,
    seed_b: int | None = None,
    is_bye: bool = False,
    winner_id: int | None = None,
    wins_a: int = 0,
    wins_b: int = 0,
    series_length: int = 1,
    advances_to: tuple[int, int] | None = None,
    advances_to_slot: str | None = None,
) -> dict:
    """Build one flattened node dict matching the post-LG-02b ``_node_to_dict``
    seam keys (carries ``wins_a`` / ``wins_b`` / ``series_length``; the old
    ``match_id`` key was dropped when ``BracketNode.match`` was removed)."""
    return {
        "bracket_round": bracket_round,
        "position": position,
        "team_a_id": team_a_id,
        "team_b_id": team_b_id,
        "seed_a": seed_a,
        "seed_b": seed_b,
        "is_bye": is_bye,
        "winner_id": winner_id,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "series_length": series_length,
        "advances_to": advances_to,
        "advances_to_slot": advances_to_slot,
    }


# ---------------------------------------------------------------------------
# §2b — default_seed_order
# ---------------------------------------------------------------------------


class TestDefaultSeedOrder(SimpleTestCase):
    """Rating-desc Seeding with team_id ASC tiebreak."""

    def test_orders_by_rating_descending(self) -> None:
        order = default_seed_order([(1, 40.0), (2, 90.0), (3, 70.0)])
        # Best rating first (index 0 == Bracket seed 1).
        self.assertEqual(order, [2, 3, 1])

    def test_team_id_ascending_tiebreak_on_equal_rating(self) -> None:
        order = default_seed_order([(5, 50.0), (2, 50.0), (8, 50.0)])
        self.assertEqual(order, [2, 5, 8])

    def test_empty_input_returns_empty(self) -> None:
        self.assertEqual(default_seed_order([]), [])

    def test_single_team(self) -> None:
        self.assertEqual(default_seed_order([(7, 12.5)]), [7])

    def test_returns_only_team_ids(self) -> None:
        order = default_seed_order([(1, 10.0), (2, 20.0)])
        self.assertEqual(set(order), {1, 2})


# ---------------------------------------------------------------------------
# §2b — build_bracket (power of two)
# ---------------------------------------------------------------------------


class TestBuildBracketPowerOfTwo(SimpleTestCase):
    """N = 4 / 8 / 16 — full bracket, no byes."""

    def test_n4_node_count_is_3(self) -> None:
        # 4 participants ⇒ 2 round-1 nodes + 1 final = 3 nodes.
        nodes = build_bracket(_participants(4))
        self.assertEqual(len(nodes), 3)

    def test_n8_node_count_is_7(self) -> None:
        nodes = build_bracket(_participants(8))
        self.assertEqual(len(nodes), 7)

    def test_n16_node_count_is_15(self) -> None:
        nodes = build_bracket(_participants(16))
        self.assertEqual(len(nodes), 15)

    def test_returns_bracketnodespec_instances(self) -> None:
        nodes = build_bracket(_participants(4))
        for n in nodes:
            self.assertIsInstance(n, BracketNodeSpec)

    def test_no_byes_for_power_of_two(self) -> None:
        nodes = build_bracket(_participants(8))
        self.assertFalse(any(n.is_bye for n in nodes))

    def test_ordered_by_round_then_position(self) -> None:
        nodes = build_bracket(_participants(8))
        keys = [(n.bracket_round, n.position) for n in nodes]
        self.assertEqual(keys, sorted(keys))

    def test_n4_round1_pairing_1vN_2v_n_minus_1(self) -> None:
        # Standard seeding: 1v4, 2v3 in round 1.
        nodes = build_bracket(_participants(4))
        r1 = [n for n in nodes if n.bracket_round == 1]
        pairs = {frozenset({n.seed_a, n.seed_b}) for n in r1}
        self.assertEqual(pairs, {frozenset({1, 4}), frozenset({2, 3})})

    def test_n8_round1_pairing(self) -> None:
        nodes = build_bracket(_participants(8))
        r1 = [n for n in nodes if n.bracket_round == 1]
        pairs = {frozenset({n.seed_a, n.seed_b}) for n in r1}
        self.assertEqual(
            pairs,
            {
                frozenset({1, 8}),
                frozenset({2, 7}),
                frozenset({3, 6}),
                frozenset({4, 5}),
            },
        )

    def test_final_node_has_no_advances_to(self) -> None:
        nodes = build_bracket(_participants(4))
        final = max(nodes, key=lambda n: n.bracket_round)
        self.assertIsNone(final.advances_to)
        self.assertIsNone(final.advances_to_slot)

    def test_every_non_final_node_wires_to_a_parent(self) -> None:
        nodes = build_bracket(_participants(8))
        max_round = max(n.bracket_round for n in nodes)
        for n in nodes:
            if n.bracket_round < max_round:
                self.assertIsNotNone(n.advances_to, f"node {n} has no parent")
                self.assertIn(n.advances_to_slot, ("a", "b"))

    def test_advances_to_slot_by_position_parity(self) -> None:
        # Two feeders of one parent fill slots a (even position) and b (odd).
        nodes = build_bracket(_participants(4))
        r1 = sorted(
            (n for n in nodes if n.bracket_round == 1), key=lambda n: n.position
        )
        self.assertEqual(r1[0].advances_to_slot, "a")
        self.assertEqual(r1[1].advances_to_slot, "b")

    def test_round1_slots_fully_populated_for_power_of_two(self) -> None:
        nodes = build_bracket(_participants(4))
        for n in (x for x in nodes if x.bracket_round == 1):
            self.assertIsNotNone(n.team_a_id)
            self.assertIsNotNone(n.team_b_id)

    def test_team_ids_map_from_participant_seeds(self) -> None:
        nodes = build_bracket(_participants(4))
        # team_id is 100 + seed per the fixture; verify the wiring.
        for n in (x for x in nodes if x.bracket_round == 1):
            if n.seed_a is not None:
                self.assertEqual(n.team_a_id, 100 + n.seed_a)
            if n.seed_b is not None:
                self.assertEqual(n.team_b_id, 100 + n.seed_b)


# ---------------------------------------------------------------------------
# §2b — build_bracket (byes / non-power-of-2)
# ---------------------------------------------------------------------------


class TestBuildBracketWithByes(SimpleTestCase):
    """N = 5 / 6 / 12 — byes for the top Bracket seeds."""

    def test_n5_has_three_byes(self) -> None:
        # Next power of two >= 5 is 8; size - N = 3 top seeds get a bye.
        nodes = build_bracket(_participants(5))
        byes = [n for n in nodes if n.is_bye]
        self.assertEqual(len(byes), 3)

    def test_n6_has_two_byes(self) -> None:
        nodes = build_bracket(_participants(6))
        byes = [n for n in nodes if n.is_bye]
        self.assertEqual(len(byes), 2)

    def test_n12_has_four_byes(self) -> None:
        # Next power of two >= 12 is 16; 16 - 12 = 4 byes.
        nodes = build_bracket(_participants(12))
        byes = [n for n in nodes if n.is_bye]
        self.assertEqual(len(byes), 4)

    def test_byes_go_to_top_seeds(self) -> None:
        nodes = build_bracket(_participants(5))
        bye_seeds = {n.seed_a for n in nodes if n.is_bye and n.seed_a is not None}
        # Top 3 seeds (1, 2, 3) receive byes.
        self.assertEqual(bye_seeds, {1, 2, 3})

    def test_bye_node_has_winner_preresolved(self) -> None:
        nodes = build_bracket(_participants(5))
        for n in (x for x in nodes if x.is_bye):
            self.assertIsNotNone(n.winner_id, f"bye node {n} has no winner_id")
            # The bye team carries forward.
            self.assertEqual(n.winner_id, n.team_a_id)

    def test_bye_node_has_one_empty_slot(self) -> None:
        nodes = build_bracket(_participants(5))
        for n in (x for x in nodes if x.is_bye):
            self.assertIsNone(n.team_b_id)
            self.assertIsNone(n.seed_b)

    def test_n5_non_bye_round1_pairing(self) -> None:
        # Only seeds 4 and 5 actually play in round 1 (4v5).
        nodes = build_bracket(_participants(5))
        played = [n for n in nodes if n.bracket_round == 1 and not n.is_bye]
        self.assertEqual(len(played), 1)
        self.assertEqual(
            frozenset({played[0].seed_a, played[0].seed_b}), frozenset({4, 5})
        )

    def test_n5_ordered_by_round_then_position(self) -> None:
        nodes = build_bracket(_participants(5))
        keys = [(n.bracket_round, n.position) for n in nodes]
        self.assertEqual(keys, sorted(keys))


# ---------------------------------------------------------------------------
# §2b — build_bracket errors
# ---------------------------------------------------------------------------


class TestBuildBracketErrors(SimpleTestCase):
    """N < 4 and duplicate seeds / team_ids raise ValueError."""

    def test_n3_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            build_bracket(_participants(3))

    def test_n0_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            build_bracket([])

    def test_duplicate_seed_raises_value_error(self) -> None:
        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=102, seed=1),
            ParticipantSpec(team_id=103, seed=3),
            ParticipantSpec(team_id=104, seed=4),
        ]
        with self.assertRaises(ValueError):
            build_bracket(dup)

    def test_duplicate_team_id_raises_value_error(self) -> None:
        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=101, seed=2),
            ParticipantSpec(team_id=103, seed=3),
            ParticipantSpec(team_id=104, seed=4),
        ]
        with self.assertRaises(ValueError):
            build_bracket(dup)


# ---------------------------------------------------------------------------
# §2b — find_next_node
# ---------------------------------------------------------------------------


class TestFindNextNode(SimpleTestCase):
    """Lowest (bracket_round, position) playable node; skips byes/played."""

    def test_returns_lowest_ready_node(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=5,
                seed_a=2,
                seed_b=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_skips_bye_nodes(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=1,
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=4,
                team_b_id=5,
                seed_a=4,
                seed_b=5,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 1))

    def test_skips_already_played_nodes(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=1,  # Bo1 Series already clinched by team_a
                winner_id=1,
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=5,
                seed_a=2,
                seed_b=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 1))

    def test_skips_nodes_with_an_empty_slot(self) -> None:
        # A later-round node whose feeder hasn't resolved (team_b_id None).
        nodes = [
            _node_dict(
                bracket_round=2, position=0, team_a_id=1, team_b_id=None, seed_a=1
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_returns_none_when_nothing_ready(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=1,  # Bo1 Series already clinched -> nothing playable
                winner_id=1,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_empty_list_returns_none(self) -> None:
        self.assertIsNone(find_next_node([]))


# ---------------------------------------------------------------------------
# §2b — advance_winner
# ---------------------------------------------------------------------------


class TestAdvanceWinner(SimpleTestCase):
    """Parent-slot mutation dicts; slot a/b by feeder position parity."""

    def _bracket_dicts(self) -> list[dict]:
        # Two round-1 feeders into a final at (2, 0).
        return [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=104,
                seed_a=1,
                seed_b=4,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=102,
                team_b_id=103,
                seed_a=2,
                seed_b=3,
                advances_to=(2, 0),
                advances_to_slot="b",
            ),
            _node_dict(bracket_round=2, position=0),
        ]

    def test_advances_into_slot_a(self) -> None:
        muts = advance_winner(
            self._bracket_dicts(), (1, 0), winner_id=101, winner_seed=1
        )
        self.assertEqual(len(muts), 1)
        m = muts[0]
        self.assertEqual(m["bracket_round"], 2)
        self.assertEqual(m["position"], 0)
        self.assertEqual(m["slot"], "a")
        self.assertEqual(m["team_id"], 101)
        self.assertEqual(m["seed"], 1)

    def test_advances_into_slot_b(self) -> None:
        muts = advance_winner(
            self._bracket_dicts(), (1, 1), winner_id=102, winner_seed=2
        )
        self.assertEqual(len(muts), 1)
        m = muts[0]
        self.assertEqual(m["slot"], "b")
        self.assertEqual(m["team_id"], 102)
        self.assertEqual(m["seed"], 2)

    def test_final_node_returns_empty_list(self) -> None:
        muts = advance_winner(
            self._bracket_dicts(), (2, 0), winner_id=101, winner_seed=1
        )
        self.assertEqual(muts, [])

    def test_mutation_dict_has_five_keys(self) -> None:
        muts = advance_winner(
            self._bracket_dicts(), (1, 0), winner_id=101, winner_seed=1
        )
        self.assertEqual(
            set(muts[0].keys()),
            {"bracket_round", "position", "slot", "team_id", "seed"},
        )


# ---------------------------------------------------------------------------
# §2b — resolve_bye_chain
# ---------------------------------------------------------------------------


class TestResolveByeChain(SimpleTestCase):
    """Cascade byes at build time into parent slots."""

    def test_bye_promotes_into_parent_slot(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=101,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=104,
                team_b_id=105,
                seed_a=4,
                seed_b=5,
                advances_to=(2, 0),
                advances_to_slot="b",
            ),
            _node_dict(bracket_round=2, position=0),
        ]
        muts = resolve_bye_chain(nodes)
        self.assertTrue(
            any(
                m["bracket_round"] == 2
                and m["position"] == 0
                and m["slot"] == "a"
                and m["team_id"] == 101
                for m in muts
            ),
            f"bye did not promote: {muts}",
        )

    def test_no_byes_returns_empty(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=104,
                seed_a=1,
                seed_b=4,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=102,
                team_b_id=103,
                seed_a=2,
                seed_b=3,
                advances_to=(2, 0),
                advances_to_slot="b",
            ),
            _node_dict(bracket_round=2, position=0),
        ]
        self.assertEqual(resolve_bye_chain(nodes), [])

    def test_mutation_shape_matches_advance_winner(self) -> None:
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=101,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _node_dict(bracket_round=2, position=0),
        ]
        muts = resolve_bye_chain(nodes)
        if muts:
            self.assertEqual(
                set(muts[0].keys()),
                {"bracket_round", "position", "slot", "team_id", "seed"},
            )


# ---------------------------------------------------------------------------
# §2b — break_tie
# ---------------------------------------------------------------------------


class TestBreakTie(SimpleTestCase):
    """Higher best-round-score wins; equal => lower Bracket seed wins."""

    def test_higher_best_round_score_advances(self) -> None:
        # seed_a=1 best 500, seed_b=4 best 800 ⇒ seed_b advances.
        winning_seed = break_tie(1, 500, 4, 800)
        self.assertEqual(winning_seed, 4)

    def test_higher_best_round_score_other_direction(self) -> None:
        winning_seed = break_tie(2, 900, 3, 400)
        self.assertEqual(winning_seed, 2)

    def test_equal_best_round_score_lower_seed_wins(self) -> None:
        # Equal best ⇒ higher Bracket seed (lower seed int) advances.
        winning_seed = break_tie(2, 600, 5, 600)
        self.assertEqual(winning_seed, 2)

    def test_equal_best_round_score_lower_seed_wins_reversed_args(self) -> None:
        winning_seed = break_tie(7, 600, 3, 600)
        self.assertEqual(winning_seed, 3)

    def test_returns_one_of_the_two_input_seeds(self) -> None:
        winning_seed = break_tie(1, 100, 8, 100)
        self.assertIn(winning_seed, (1, 8))


# ---------------------------------------------------------------------------
# LG-02a-2 §1 — stage_progress (STAGE-based Bracket progress)
# ---------------------------------------------------------------------------


class TestStageProgress(SimpleTestCase):
    """Pure-unit: ``stage_progress(nodes) -> (completed_stages, total_stages)``.

    total_stages = max ``bracket_round`` (0 when empty). completed_stages =
    count of Bracket rounds in which every non-bye node has ``winner_id`` set
    (a round of all byes is vacuously complete). LG-02a-2 seam contract §1.
    """

    def _bracket_n4(
        self,
        *,
        r1_winners: tuple[int | None, int | None] = (None, None),
        final_winner: int | None = None,
    ) -> list[dict]:
        """A 4-team bracket (2 round-1 nodes + 1 final) as flat dicts."""
        w0, w1 = r1_winners
        return [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=104,
                seed_a=1,
                seed_b=4,
                winner_id=w0,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=102,
                team_b_id=103,
                seed_a=2,
                seed_b=3,
                winner_id=w1,
                advances_to=(2, 0),
                advances_to_slot="b",
            ),
            _node_dict(
                bracket_round=2,
                position=0,
                team_a_id=101 if w0 else None,
                team_b_id=102 if w1 else None,
                seed_a=1 if w0 else None,
                seed_b=2 if w1 else None,
                winner_id=final_winner,
            ),
        ]

    def test_empty_returns_zero_zero(self) -> None:
        self.assertEqual(stage_progress([]), (0, 0))

    def test_returns_a_two_tuple_of_ints(self) -> None:
        completed, total = stage_progress(self._bracket_n4())
        self.assertIsInstance(completed, int)
        self.assertIsInstance(total, int)

    def test_total_is_max_bracket_round(self) -> None:
        # N=4 ⇒ 2 Bracket rounds (ceil(log2(4)) == 2).
        _completed, total = stage_progress(self._bracket_n4())
        self.assertEqual(total, 2)

    def test_round_1_no_winners_completes_zero_stages(self) -> None:
        completed, total = stage_progress(self._bracket_n4())
        self.assertEqual((completed, total), (0, 2))

    def test_all_round_1_winners_set_completes_stage_1(self) -> None:
        # Both round-1 nodes resolved, final not played ⇒ stage 1 complete.
        completed, total = stage_progress(self._bracket_n4(r1_winners=(101, 102)))
        self.assertEqual((completed, total), (1, 2))

    def test_full_bracket_completes_all_stages(self) -> None:
        completed, total = stage_progress(
            self._bracket_n4(r1_winners=(101, 102), final_winner=101)
        )
        self.assertEqual((completed, total), (2, 2))

    def test_all_bye_round_is_vacuously_complete(self) -> None:
        # A whole round of byes (no non-bye nodes) counts as complete even
        # without an explicit winner on every node.
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                seed_a=1,
                is_bye=True,
                winner_id=101,
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=102,
                seed_a=2,
                is_bye=True,
                winner_id=102,
            ),
            # Round 2 is the real game, unplayed.
            _node_dict(
                bracket_round=2,
                position=0,
                team_a_id=101,
                team_b_id=102,
                seed_a=1,
                seed_b=2,
                winner_id=None,
            ),
        ]
        completed, total = stage_progress(nodes)
        # Round 1 (all byes) complete, round 2 not ⇒ 1 of 2.
        self.assertEqual((completed, total), (1, 2))

    def test_partial_round_is_not_complete(self) -> None:
        # One of two round-1 non-bye nodes resolved ⇒ stage 1 NOT complete.
        completed, _total = stage_progress(self._bracket_n4(r1_winners=(101, None)))
        self.assertEqual(completed, 0)

    def test_bye_mixed_round_ignores_bye_node_winner_requirement(self) -> None:
        # A round with one bye node (winner pre-set) and one real node: the
        # round is complete iff the single NON-bye node has a winner.
        nodes = [
            _node_dict(
                bracket_round=1,
                position=0,
                team_a_id=101,
                seed_a=1,
                is_bye=True,
                winner_id=101,
            ),
            _node_dict(
                bracket_round=1,
                position=1,
                team_a_id=104,
                team_b_id=105,
                seed_a=4,
                seed_b=5,
                winner_id=104,  # the real game is decided
            ),
        ]
        completed, total = stage_progress(nodes)
        self.assertEqual((completed, total), (1, 1))


# ---------------------------------------------------------------------------
# §2 — Defensive: no Django imports leaked into the pure module
# ---------------------------------------------------------------------------


class TestNoDjangoImportsLeaked(SimpleTestCase):
    """Importing ``matches.bracket`` in a fresh subprocess must not pull in
    ``django.*`` — the allowlist is ``dataclasses`` + ``typing`` + ``math`` +
    ``collections``. Mirrors the LG-01 ``test_standings.py`` precedent.
    """

    def test_pure_module_does_not_pull_in_django(self) -> None:
        import pathlib
        import textwrap

        here = pathlib.Path(__file__).resolve()
        project_root = None
        for parent in here.parents:
            if (parent / "manage.py").exists():
                project_root = parent
                break
        self.assertIsNotNone(project_root, "could not locate manage.py from test file")

        script = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(project_root)!r})
            import matches.bracket  # noqa: F401

            offenders = sorted(
                name
                for name in sys.modules
                if name == "django"
                or name.startswith("django.")
                or name == "matches.models"
            )
            if offenders:
                print("LEAK:" + ",".join(offenders))
                sys.exit(1)
            sys.exit(0)
            """)
        result = run_project_python(script, timeout=30)
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
        )

    def test_stage_progress_pulls_in_no_django(self) -> None:
        """LG-02a-2 §1 purity assertion: importing ``matches.bracket`` AND
        calling ``stage_progress`` in a fresh subprocess must not pull in
        ``django.*`` / ``matches.models`` — the new function imports nothing
        new (stdlib only). Mirrors ``test_pure_module_does_not_pull_in_django``.
        """
        import pathlib
        import textwrap

        here = pathlib.Path(__file__).resolve()
        project_root = None
        for parent in here.parents:
            if (parent / "manage.py").exists():
                project_root = parent
                break
        self.assertIsNotNone(project_root, "could not locate manage.py from test file")

        script = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(project_root)!r})
            from matches.bracket import stage_progress  # noqa: F401

            # Exercise it so a lazy import inside the function body would fire.
            stage_progress([])
            stage_progress([
                {{"bracket_round": 1, "position": 0, "is_bye": False,
                  "winner_id": 7}},
            ])

            offenders = sorted(
                name
                for name in sys.modules
                if name == "django"
                or name.startswith("django.")
                or name == "matches.models"
            )
            if offenders:
                print("LEAK:" + ",".join(offenders))
                sys.exit(1)
            sys.exit(0)
            """)
        result = run_project_python(script, timeout=30)
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
        )


# ===========================================================================
# LG-02b — Best-of-N series bracket nodes
# ===========================================================================
#
# NEW classes appended below (existing classes above are NOT modified).
# Seam contract: ``.claude/worktrees/lg-02b-seam-contract.md``.
#
# ``clinch_threshold`` / ``series_winner_slot`` are pure series math; the new
# ``find_next_node`` predicate consumes flat dicts carrying ``wins_a`` /
# ``wins_b`` / ``series_length`` and NO ``match_id``. These imports are done
# LAZILY inside each class so the new functions' absence (pre-Code-landing)
# isolates the failure to these new classes and does NOT break the existing
# (passing) classes above at module-collection time.


def _series_node_dict(
    *,
    bracket_round: int,
    position: int,
    team_a_id: int | None = None,
    team_b_id: int | None = None,
    seed_a: int | None = None,
    seed_b: int | None = None,
    is_bye: bool = False,
    winner_id: int | None = None,
    wins_a: int = 0,
    wins_b: int = 0,
    series_length: int = 3,
    advances_to: tuple[int, int] | None = None,
    advances_to_slot: str | None = None,
) -> dict:
    """A flat node dict in the NEW LG-02b series shape.

    Carries ``wins_a`` / ``wins_b`` / ``series_length`` and DROPS ``match_id``
    (the new ``find_next_node`` predicate keys playability on the series score,
    not on a single attached Match). Mirrors the LG-02a ``_node_dict`` style
    plus the three new keys, minus ``match_id``.
    """
    return {
        "bracket_round": bracket_round,
        "position": position,
        "team_a_id": team_a_id,
        "team_b_id": team_b_id,
        "seed_a": seed_a,
        "seed_b": seed_b,
        "is_bye": is_bye,
        "winner_id": winner_id,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "series_length": series_length,
        "advances_to": advances_to,
        "advances_to_slot": advances_to_slot,
    }


class TestClinchThreshold(SimpleTestCase):
    """``clinch_threshold(series_length) -> int``: wins needed to clinch."""

    def test_best_of_1_needs_1(self) -> None:
        from matches.bracket import clinch_threshold

        self.assertEqual(clinch_threshold(1), 1)

    def test_best_of_3_needs_2(self) -> None:
        from matches.bracket import clinch_threshold

        self.assertEqual(clinch_threshold(3), 2)

    def test_best_of_5_needs_3(self) -> None:
        from matches.bracket import clinch_threshold

        self.assertEqual(clinch_threshold(5), 3)


class TestSeriesWinnerSlot(SimpleTestCase):
    """``series_winner_slot(wins_a, wins_b, series_length) -> 'a'|'b'|None``."""

    def test_below_threshold_returns_none(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertIsNone(series_winner_slot(0, 0, 3))
        self.assertIsNone(series_winner_slot(1, 0, 3))
        self.assertIsNone(series_winner_slot(0, 1, 3))

    def test_a_at_threshold_returns_a(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(1, 0, 1), "a")

    def test_b_at_threshold_returns_b(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(0, 1, 1), "b")

    def test_bo3_boundary_one_one_is_none(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertIsNone(series_winner_slot(1, 1, 3))

    def test_bo3_two_zero_is_a(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(2, 0, 3), "a")

    def test_bo3_zero_two_is_b(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(0, 2, 3), "b")

    def test_bo5_two_two_is_none(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertIsNone(series_winner_slot(2, 2, 5))

    def test_bo5_three_zero_is_a(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(3, 0, 5), "a")

    def test_both_at_threshold_guard_a_checked_first(self) -> None:
        # An impossible-in-practice double-clinch must resolve deterministically:
        # ``a`` is checked first, so (2, 2, 3) returns "a".
        from matches.bracket import series_winner_slot

        self.assertEqual(series_winner_slot(2, 2, 3), "a")

    def test_returns_a_b_or_none_only(self) -> None:
        from matches.bracket import series_winner_slot

        self.assertIn(series_winner_slot(2, 1, 3), ("a", "b", None))
        self.assertIn(series_winner_slot(1, 1, 3), ("a", "b", None))


class TestFindNextNodeSeries(SimpleTestCase):
    """The NEW ``find_next_node`` predicate over series flat dicts.

    A node is playable when both slots are filled, it is not a bye, and
    ``series_winner_slot(wins_a, wins_b, series_length) is None`` (the series is
    not yet clinched). A clinched node is skipped; a half-played Bo3 stays
    playable; a Bo1 with one recorded win is clinched (skipped). Lowest
    (bracket_round, position) returned first. No ``match_id`` key is read.
    """

    def test_returns_playable_unstarted_node(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                series_length=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_clinched_node_not_returned(self) -> None:
        from matches.bracket import find_next_node

        # Bo3 with 2-0 ⇒ clinched ⇒ NOT playable.
        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=2,
                wins_b=0,
                series_length=3,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_half_played_bo3_still_playable(self) -> None:
        from matches.bracket import find_next_node

        # Bo3 with 1-0 ⇒ not clinched ⇒ STILL playable (next game needed).
        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=1,
                wins_b=0,
                series_length=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_bo1_with_one_win_is_clinched_not_playable(self) -> None:
        from matches.bracket import find_next_node

        # Bo1 with 1 recorded win ⇒ clinched ⇒ NOT playable.
        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=1,
                wins_b=0,
                series_length=1,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_skips_bye_nodes(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=1,
                series_length=3,
            ),
            _series_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=4,
                team_b_id=5,
                seed_a=4,
                seed_b=5,
                series_length=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 1))

    def test_skips_nodes_with_an_empty_slot(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _series_node_dict(
                bracket_round=2,
                position=0,
                team_a_id=1,
                team_b_id=None,
                seed_a=1,
                series_length=3,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_returns_lowest_round_position_first(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=5,
                seed_a=2,
                seed_b=3,
                series_length=3,
            ),
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                series_length=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_returns_none_when_all_clinched(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _series_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=4,
                wins_a=2,
                wins_b=1,
                series_length=3,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_empty_list_returns_none(self) -> None:
        from matches.bracket import find_next_node

        self.assertIsNone(find_next_node([]))


# ===========================================================================
# LG-02b-2 — per-Bracket-round Series escalation: series_length_for_round
# ===========================================================================
#
# NEW class appended below (existing classes above are NOT modified).
# Seam contract: ``.claude/worktrees/lg-02b-2-seam-contract.md`` §2a / §6a.
#
# ``series_length_for_round(bracket_round, total_rounds, *, final, semifinal,
# quarterfinal, earlier) -> int`` resolves a node's Series length from its
# depth below the final (``depth = total_rounds - bracket_round``): depth 0 ->
# final, 1 -> semifinal, 2 -> quarterfinal, >= 3 -> earlier. The four slot args
# are KEYWORD-ONLY. Pure integer dispatch; no new import (the frozen allowlist
# is unchanged, so ``TestNoDjangoImportsLeaked`` above stays green). The
# function is imported LAZILY inside each method so its absence (pre-Code-
# landing) isolates the failure to THIS class only.


class TestSeriesLengthForRound(SimpleTestCase):
    """Depth-anchored Series-length resolver (LG-02b-2 §2a)."""

    # Four DISTINCT slot values so a misrouted depth resolves to the wrong int
    # and the test catches it. final=5, semifinal=3, quarterfinal=7, earlier=9
    # (the 7/9 are deliberately NOT in the {1,3,5} ship set — the pure function
    # does NOT validate the slot values, it only dispatches by depth).
    _SLOTS = {"final": 5, "semifinal": 3, "quarterfinal": 7, "earlier": 9}

    # -- depth boundaries (total_rounds picked so each depth is hit) ----------

    def test_depth_0_resolves_to_final(self) -> None:
        from matches.bracket import series_length_for_round

        # depth = total_rounds - bracket_round = 4 - 4 = 0 -> final.
        self.assertEqual(series_length_for_round(4, 4, **self._SLOTS), 5)

    def test_depth_1_resolves_to_semifinal(self) -> None:
        from matches.bracket import series_length_for_round

        # depth = 4 - 3 = 1 -> semifinal.
        self.assertEqual(series_length_for_round(3, 4, **self._SLOTS), 3)

    def test_depth_2_resolves_to_quarterfinal(self) -> None:
        from matches.bracket import series_length_for_round

        # depth = 4 - 2 = 2 -> quarterfinal.
        self.assertEqual(series_length_for_round(2, 4, **self._SLOTS), 7)

    def test_depth_3_resolves_to_earlier(self) -> None:
        from matches.bracket import series_length_for_round

        # depth = 4 - 1 = 3 -> earlier (the depth->=3 fall-through).
        self.assertEqual(series_length_for_round(1, 4, **self._SLOTS), 9)

    def test_depth_4_resolves_to_earlier(self) -> None:
        from matches.bracket import series_length_for_round

        # depth = 5 - 1 = 4 (>= 3) -> earlier (still the else branch).
        self.assertEqual(series_length_for_round(1, 5, **self._SLOTS), 9)

    # -- worked sweep: total_rounds = 2 (N=4) ---------------------------------

    def test_n4_sweep_round2_is_final(self) -> None:
        from matches.bracket import series_length_for_round

        # N=4: 2 Bracket rounds. round 2 = final (depth 0).
        self.assertEqual(series_length_for_round(2, 2, **self._SLOTS), 5)

    def test_n4_sweep_round1_is_semifinal(self) -> None:
        from matches.bracket import series_length_for_round

        # N=4: round 1 = semifinal (depth 1).
        self.assertEqual(series_length_for_round(1, 2, **self._SLOTS), 3)

    # -- worked sweep: total_rounds = 3 (N=8) ---------------------------------

    def test_n8_sweep_round3_is_final(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertEqual(series_length_for_round(3, 3, **self._SLOTS), 5)

    def test_n8_sweep_round2_is_semifinal(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertEqual(series_length_for_round(2, 3, **self._SLOTS), 3)

    def test_n8_sweep_round1_is_quarterfinal(self) -> None:
        from matches.bracket import series_length_for_round

        # N=8: round 1 = quarterfinal (depth 2).
        self.assertEqual(series_length_for_round(1, 3, **self._SLOTS), 7)

    # -- worked sweep: total_rounds = 4 (N=16) --------------------------------

    def test_n16_sweep_round4_is_final(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertEqual(series_length_for_round(4, 4, **self._SLOTS), 5)

    def test_n16_sweep_round3_is_semifinal(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertEqual(series_length_for_round(3, 4, **self._SLOTS), 3)

    def test_n16_sweep_round2_is_quarterfinal(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertEqual(series_length_for_round(2, 4, **self._SLOTS), 7)

    def test_n16_sweep_round1_is_earlier(self) -> None:
        from matches.bracket import series_length_for_round

        # N=16: round 1 = depth 3 -> earlier.
        self.assertEqual(series_length_for_round(1, 4, **self._SLOTS), 9)

    # -- Bo1-everywhere byte-equivalence (locked-decision-5) ------------------

    def test_all_slots_one_resolves_to_one_at_every_depth(self) -> None:
        from matches.bracket import series_length_for_round

        ones = {"final": 1, "semifinal": 1, "quarterfinal": 1, "earlier": 1}
        for total_rounds in (2, 3, 4):
            for bracket_round in range(1, total_rounds + 1):
                self.assertEqual(
                    series_length_for_round(bracket_round, total_rounds, **ones),
                    1,
                    f"round {bracket_round}/{total_rounds} should be Bo1",
                )

    # -- signature is keyword-only past total_rounds --------------------------

    def test_slot_args_are_keyword_only(self) -> None:
        from matches.bracket import series_length_for_round

        # Passing a slot positionally past total_rounds is a TypeError (the
        # signature pins the four slots after ``*``).
        with self.assertRaises(TypeError):
            series_length_for_round(1, 4, 5, 3, 7, 9)  # type: ignore[misc]

    def test_returns_int(self) -> None:
        from matches.bracket import series_length_for_round

        self.assertIsInstance(series_length_for_round(1, 2, **self._SLOTS), int)


# Reference to silence unused-import warnings if BracketNodeSpec is dropped.
_ = BracketNodeSpec


# ===========================================================================
# LG-02c — Double-elimination tournaments (pure-unit)
# ===========================================================================
#
# NEW classes appended below (existing classes above are NOT modified — they
# stay green as single-elim regression guards). Seam contract:
# ``.claude/worktrees/lg-02c-seam-contract.md`` §2 (pure module) / §6a (test
# boundary). Every new pure name is imported LAZILY inside each method so its
# absence (pre-Code-landing) isolates the failure to THESE classes only and
# does NOT break the existing (passing) classes above at collection time.
#
# The DE builder hosts TWO coupled trees in one BracketNodeSpec list, tagged by
# ``bracket_type`` ("winners"/"losers"/"grand_final"). A WB node's LOSER drops
# into an LB slot (``loser_advances_to`` = (bracket_type, round, position) triple
# + ``loser_advances_to_slot``); GF1's loser feeds GF2 (the Bracket reset).
# Tests assert on STRUCTURE (node counts per bracket_type, the cross-bracket
# wiring coords, ``depth`` values, byes / Drop-bye collapse, the
# ``find_next_node`` total order, ``stage_progress`` group counts) — NEVER on
# simulated point totals.


def _de_node_dict(
    *,
    bracket_type: str = "winners",
    bracket_round: int,
    position: int,
    team_a_id: int | None = None,
    team_b_id: int | None = None,
    seed_a: int | None = None,
    seed_b: int | None = None,
    is_bye: bool = False,
    winner_id: int | None = None,
    wins_a: int = 0,
    wins_b: int = 0,
    series_length: int = 1,
    advances_to: tuple[int, int] | None = None,
    advances_to_slot: str | None = None,
    loser_advances_to: tuple[str, int, int] | None = None,
    loser_advances_to_slot: str | None = None,
) -> dict:
    """A flattened node dict in the LG-02c double-elim ``_node_to_dict`` shape.

    Adds the three new keys (``bracket_type``, ``loser_advances_to`` triple,
    ``loser_advances_to_slot``) to the LG-02b series-node shape. The existing
    ``advances_to`` key stays a 2-tuple ``(bracket_round, position)``;
    ``loser_advances_to`` is a 3-tuple ``(bracket_type, round, position)`` (the
    Drop crosses brackets, so the coord carries the destination bracket).
    """
    return {
        "bracket_type": bracket_type,
        "bracket_round": bracket_round,
        "position": position,
        "team_a_id": team_a_id,
        "team_b_id": team_b_id,
        "seed_a": seed_a,
        "seed_b": seed_b,
        "is_bye": is_bye,
        "winner_id": winner_id,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "series_length": series_length,
        "advances_to": advances_to,
        "advances_to_slot": advances_to_slot,
        "loser_advances_to": loser_advances_to,
        "loser_advances_to_slot": loser_advances_to_slot,
    }


def _de_participants(n: int) -> list:
    """``n`` ParticipantSpec, Bracket seed 1..n, team_id = 100 + seed."""
    from matches.bracket import ParticipantSpec

    return [ParticipantSpec(team_id=100 + s, seed=s) for s in range(1, n + 1)]


class TestSeriesLengthForDepth(SimpleTestCase):
    """``series_length_for_depth(depth, *, final, semifinal, quarterfinal,
    earlier)`` — the extracted depth->slot dispatch that
    ``series_length_for_round`` now delegates to (LG-02c §2b)."""

    # Four DISTINCT slot values so a misrouted depth resolves to the wrong int.
    _SLOTS = {"final": 5, "semifinal": 3, "quarterfinal": 7, "earlier": 9}

    def test_depth_0_resolves_to_final(self) -> None:
        from matches.bracket import series_length_for_depth

        self.assertEqual(series_length_for_depth(0, **self._SLOTS), 5)

    def test_depth_1_resolves_to_semifinal(self) -> None:
        from matches.bracket import series_length_for_depth

        self.assertEqual(series_length_for_depth(1, **self._SLOTS), 3)

    def test_depth_2_resolves_to_quarterfinal(self) -> None:
        from matches.bracket import series_length_for_depth

        self.assertEqual(series_length_for_depth(2, **self._SLOTS), 7)

    def test_depth_3_resolves_to_earlier(self) -> None:
        from matches.bracket import series_length_for_depth

        self.assertEqual(series_length_for_depth(3, **self._SLOTS), 9)

    def test_depth_4_resolves_to_earlier(self) -> None:
        from matches.bracket import series_length_for_depth

        # depth >= 3 is the catch-all -> earlier.
        self.assertEqual(series_length_for_depth(4, **self._SLOTS), 9)

    def test_slot_args_are_keyword_only(self) -> None:
        from matches.bracket import series_length_for_depth

        # The four slot args sit after ``*`` — passing them positionally raises.
        with self.assertRaises(TypeError):
            series_length_for_depth(0, 5, 3, 7, 9)  # type: ignore[misc]

    def test_returns_int(self) -> None:
        from matches.bracket import series_length_for_depth

        self.assertIsInstance(series_length_for_depth(0, **self._SLOTS), int)

    def test_series_length_for_round_delegates_with_identical_results(self) -> None:
        # series_length_for_round(bracket_round, total_rounds, ...) ==
        # series_length_for_depth(total_rounds - bracket_round, ...). The
        # delegation must be transparent for representative (round, total) pairs.
        from matches.bracket import series_length_for_depth, series_length_for_round

        for total_rounds in (2, 3, 4):
            for bracket_round in range(1, total_rounds + 1):
                self.assertEqual(
                    series_length_for_round(bracket_round, total_rounds, **self._SLOTS),
                    series_length_for_depth(
                        total_rounds - bracket_round, **self._SLOTS
                    ),
                    f"delegation mismatch at round {bracket_round}/{total_rounds}",
                )


class TestBuildDoubleElimBracket(SimpleTestCase):
    """``build_double_elim_bracket(participants)`` — the two-tree builder.

    N=4 / N=8 (power-of-two, no WB byes) and N=5 / N=6 (with WB byes). Asserts
    node counts per ``bracket_type``, the loser-drop coords, GF1/GF2 wiring, the
    per-spec ``depth`` values, and the ValueError guards. The internal
    (bracket_round, position) numbering scheme is NOT asserted (only the
    cross-bracket wiring coords + depth are pinned per §2c).
    """

    def _build(self, n: int) -> list:
        from matches.bracket import build_double_elim_bracket

        return build_double_elim_bracket(_de_participants(n))

    def _by_type(self, specs: list) -> dict:
        out: dict[str, list] = {"winners": [], "losers": [], "grand_final": []}
        for s in specs:
            out[s.bracket_type].append(s)
        return out

    # -- node counts per bracket_type (power-of-two) --------------------------

    def test_n4_winners_has_three_nodes(self) -> None:
        # WB = the single-elim tree for 4 teams = 3 nodes (2 R1 + 1 WB final).
        parts = self._by_type(self._build(4))
        self.assertEqual(len(parts["winners"]), 3)

    def test_n4_losers_has_two_nodes(self) -> None:
        # LB for 4 teams: LB-R1 (one node consuming the 2 WB-R1 losers) +
        # LB-final (consuming the LB-R1 winner + the WB-final loser) = 2 nodes.
        parts = self._by_type(self._build(4))
        self.assertEqual(len(parts["losers"]), 2)

    def test_n4_grand_final_has_two_nodes(self) -> None:
        # GF1 + GF2 (the Bracket reset) always = 2 nodes.
        parts = self._by_type(self._build(4))
        self.assertEqual(len(parts["grand_final"]), 2)

    def test_n8_winners_has_seven_nodes(self) -> None:
        parts = self._by_type(self._build(8))
        self.assertEqual(len(parts["winners"]), 7)

    def test_n8_grand_final_has_two_nodes(self) -> None:
        parts = self._by_type(self._build(8))
        self.assertEqual(len(parts["grand_final"]), 2)

    def test_n8_losers_node_count(self) -> None:
        # Standard double-elim LB for 8 teams = 6 nodes (2+1 minor/major pairs:
        # LB-R1 2 nodes, LB-R2 2 nodes, LB-R3 1 node, LB-final 1 node).
        parts = self._by_type(self._build(8))
        self.assertEqual(len(parts["losers"]), 6)

    # -- every spec carries a bracket_type from the locked vocabulary ---------

    def test_every_spec_bracket_type_in_vocabulary(self) -> None:
        for spec in self._build(8):
            self.assertIn(spec.bracket_type, ("winners", "losers", "grand_final"))

    # -- WB non-bye node loser-drop coords ------------------------------------

    def test_wb_non_bye_nodes_drop_into_losers(self) -> None:
        parts = self._by_type(self._build(8))
        for wb in parts["winners"]:
            if wb.is_bye:
                continue
            # A WB non-bye node's loser drops into an LB slot.
            self.assertIsNotNone(
                wb.loser_advances_to,
                f"WB node {wb.bracket_round}/{wb.position} has no loser dest",
            )
            dest_bracket = wb.loser_advances_to[0]
            self.assertEqual(dest_bracket, "losers")
            self.assertIn(wb.loser_advances_to_slot, ("a", "b"))

    def test_loser_advances_to_is_a_triple_coord(self) -> None:
        parts = self._by_type(self._build(4))
        wb = next(w for w in parts["winners"] if not w.is_bye)
        # (bracket_type, bracket_round, position) triple.
        self.assertEqual(len(wb.loser_advances_to), 3)

    # -- Grand final wiring ---------------------------------------------------

    def test_gf1_loser_advances_to_gf2(self) -> None:
        # GF1's loser feeds GF2 (so the LB-champ path advances both into GF2).
        parts = self._by_type(self._build(4))
        # GF1 is the grand_final node with a non-None advances_to (it points at
        # GF2); GF2 is the one with advances_to None.
        gfs = parts["grand_final"]
        gf1 = next(g for g in gfs if g.advances_to is not None)
        self.assertIsNotNone(gf1.loser_advances_to)
        self.assertEqual(gf1.loser_advances_to[0], "grand_final")

    def test_gf2_advances_to_and_loser_advances_to_are_none(self) -> None:
        parts = self._by_type(self._build(4))
        gfs = parts["grand_final"]
        gf2 = next(g for g in gfs if g.advances_to is None)
        self.assertIsNone(gf2.advances_to)
        self.assertIsNone(gf2.loser_advances_to)

    # -- depth = distance-to-GF1 ----------------------------------------------

    def test_grand_final_nodes_are_depth_zero(self) -> None:
        parts = self._by_type(self._build(4))
        for gf in parts["grand_final"]:
            self.assertEqual(gf.depth, 0, "GF1/GF2 are depth 0")

    def test_wb_final_is_depth_one(self) -> None:
        # The WB final (the winners node with no winners-bracket advances_to that
        # feeds GF) sits one step below GF1 -> depth 1.
        parts = self._by_type(self._build(4))
        # WB final = the winners node at the highest bracket_round.
        wb_final = max(parts["winners"], key=lambda s: s.bracket_round)
        self.assertEqual(wb_final.depth, 1)

    def test_lb_final_is_depth_one(self) -> None:
        parts = self._by_type(self._build(4))
        lb_final = max(parts["losers"], key=lambda s: s.bracket_round)
        self.assertEqual(lb_final.depth, 1)

    def test_every_spec_carries_an_integer_depth(self) -> None:
        for spec in self._build(8):
            self.assertIsInstance(spec.depth, int, f"{spec} has non-int depth")

    # -- WB byes for N=5 / N=6 ------------------------------------------------

    def test_n5_winners_has_three_byes(self) -> None:
        parts = self._by_type(self._build(5))
        byes = [w for w in parts["winners"] if w.is_bye]
        self.assertEqual(len(byes), 3)

    def test_n6_winners_has_two_byes(self) -> None:
        parts = self._by_type(self._build(6))
        byes = [w for w in parts["winners"] if w.is_bye]
        self.assertEqual(len(byes), 2)

    def test_byes_only_in_winners_bracket(self) -> None:
        parts = self._by_type(self._build(6))
        for s in parts["losers"] + parts["grand_final"]:
            self.assertFalse(s.is_bye, "LB / GF specs must not be byes pre-resolve")

    def test_an_lb_node_fed_by_two_byes_is_an_empty_bye(self) -> None:
        # No loser ever reaches it, so it must not be waited for. Such nodes
        # exist when fewer than a quarter of the slots are real R1 pairings.
        for n, empty in ((5, [1]), (9, [1, 2, 3]), (10, [1, 3]), (11, [1]), (12, [])):
            with self.subTest(n=n):
                parts = self._by_type(self._build(n))
                byes = [s for s in parts["losers"] if s.is_bye]
                self.assertEqual({s.bracket_round for s in byes} - {1}, set())
                self.assertEqual(sorted(s.position for s in byes), empty)

    # -- error guards (mirror build_bracket) ----------------------------------

    def test_n3_raises_value_error(self) -> None:
        from matches.bracket import build_double_elim_bracket

        with self.assertRaises(ValueError):
            build_double_elim_bracket(_de_participants(3))

    def test_empty_raises_value_error(self) -> None:
        from matches.bracket import build_double_elim_bracket

        with self.assertRaises(ValueError):
            build_double_elim_bracket([])

    def test_duplicate_seed_raises_value_error(self) -> None:
        from matches.bracket import ParticipantSpec, build_double_elim_bracket

        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=102, seed=1),
            ParticipantSpec(team_id=103, seed=3),
            ParticipantSpec(team_id=104, seed=4),
        ]
        with self.assertRaises(ValueError):
            build_double_elim_bracket(dup)

    def test_duplicate_team_id_raises_value_error(self) -> None:
        from matches.bracket import ParticipantSpec, build_double_elim_bracket

        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=101, seed=2),
            ParticipantSpec(team_id=103, seed=3),
            ParticipantSpec(team_id=104, seed=4),
        ]
        with self.assertRaises(ValueError):
            build_double_elim_bracket(dup)


class TestAdvanceLoser(SimpleTestCase):
    """``advance_loser(nodes, node_position, loser_id, loser_seed)`` — the Drop
    mutation (parallel to ``advance_winner``). Reads ``loser_advances_to`` /
    ``loser_advances_to_slot`` off the resolved node; the mutation dict carries
    a ``bracket_type`` key (the LB destination's)."""

    def _wb_drop_nodes(self) -> list[dict]:
        # A resolved WB node whose loser drops into an LB node at ("losers",1,0)
        # slot "b", plus that LB destination node.
        return [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=104,
                seed_a=1,
                seed_b=4,
                advances_to=(2, 0),
                advances_to_slot="a",
                loser_advances_to=("losers", 1, 0),
                loser_advances_to_slot="b",
            ),
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
            ),
        ]

    def test_drops_loser_into_lb_slot(self) -> None:
        from matches.bracket import advance_loser

        muts = advance_loser(
            self._wb_drop_nodes(),
            ("winners", 1, 0),
            loser_id=104,
            loser_seed=4,
        )
        self.assertEqual(len(muts), 1)
        m = muts[0]
        self.assertEqual(m["bracket_type"], "losers")
        self.assertEqual(m["bracket_round"], 1)
        self.assertEqual(m["position"], 0)
        self.assertEqual(m["slot"], "b")
        self.assertEqual(m["team_id"], 104)
        self.assertEqual(m["seed"], 4)

    def test_mutation_dict_has_six_keys_including_bracket_type(self) -> None:
        from matches.bracket import advance_loser

        muts = advance_loser(
            self._wb_drop_nodes(), ("winners", 1, 0), loser_id=104, loser_seed=4
        )
        self.assertEqual(
            set(muts[0].keys()),
            {"bracket_type", "bracket_round", "position", "slot", "team_id", "seed"},
        )

    def test_empty_list_when_loser_advances_to_is_none(self) -> None:
        from matches.bracket import advance_loser

        # An LB node (or GF2, or a single-elim WB node) has no loser dest.
        nodes = [
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
                team_a_id=104,
                team_b_id=105,
                seed_a=4,
                seed_b=5,
                loser_advances_to=None,
            ),
        ]
        muts = advance_loser(nodes, ("losers", 1, 0), loser_id=105, loser_seed=5)
        self.assertEqual(muts, [])

    def test_empty_list_when_node_not_found(self) -> None:
        from matches.bracket import advance_loser

        muts = advance_loser(
            self._wb_drop_nodes(),
            ("winners", 9, 9),  # no such node
            loser_id=104,
            loser_seed=4,
        )
        self.assertEqual(muts, [])


class TestResolveByeChainDropBye(SimpleTestCase):
    """A WB bye produces NO loser, so the matching LB slot can never fill ->
    that LB node collapses (Drop bye): the surviving LB opponent auto-advances
    (``is_bye=True``, ``winner_id`` set). The returned collapse mutation carries
    a ``bracket_type`` key.

    Single-elim ``resolve_bye_chain`` behaviour stays byte-identical (covered by
    ``TestResolveByeChain`` above, which stays green)."""

    def _drop_bye_nodes(self) -> list[dict]:
        # WB bye at ("winners",1,0): team 101 auto-advances, NO loser. Its loser
        # would have dropped into LB node ("losers",1,0) slot "a". The other LB
        # feeder is a real WB node's loser landing in slot "b" (team 105). With
        # slot "a" feeder permanently empty (the bye produced no loser), the LB
        # node must collapse so 105 auto-advances.
        return [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=101,
                advances_to=(2, 0),
                advances_to_slot="a",
                loser_advances_to=("losers", 1, 0),
                loser_advances_to_slot="a",
            ),
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=1,
                team_a_id=104,
                team_b_id=105,
                seed_a=4,
                seed_b=5,
                advances_to=(2, 0),
                advances_to_slot="b",
                loser_advances_to=("losers", 1, 0),
                loser_advances_to_slot="b",
            ),
            # LB node fed only by the two WB-R1 losers. Slot "b" got team 105
            # (the real WB game's loser); slot "a"'s feeder was the bye -> empty.
            # It advances into an LB-final at ("losers",2,0) so the collapse
            # promotion emits an observable bracket_type-tagged mutation.
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
                team_a_id=None,
                team_b_id=105,
                seed_a=None,
                seed_b=5,
                advances_to=(2, 0),
                advances_to_slot="a",
            ),
            _de_node_dict(
                bracket_type="losers",
                bracket_round=2,
                position=0,
            ),
        ]

    def test_drop_bye_collapses_lb_node(self) -> None:
        from matches.bracket import resolve_bye_chain

        muts = resolve_bye_chain(self._drop_bye_nodes())
        # The LB node's surviving opponent (105) auto-advances out of the
        # collapsed node. A collapse mutation targets the LB node's parent OR
        # marks the LB node resolved — at minimum a loser-side mutation carrying
        # bracket_type must be emitted for the Drop-bye collapse.
        lb_muts = [m for m in muts if m.get("bracket_type") is not None]
        self.assertTrue(
            lb_muts,
            f"a Drop-bye collapse must emit a bracket_type-tagged mutation; got {muts}",
        )

    def test_no_byes_returns_empty(self) -> None:
        from matches.bracket import resolve_bye_chain

        nodes = [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=101,
                team_b_id=104,
                seed_a=1,
                seed_b=4,
                advances_to=(2, 0),
                advances_to_slot="a",
                loser_advances_to=("losers", 1, 0),
                loser_advances_to_slot="a",
            ),
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=1,
                team_a_id=102,
                team_b_id=103,
                seed_a=2,
                seed_b=3,
                advances_to=(2, 0),
                advances_to_slot="b",
                loser_advances_to=("losers", 1, 0),
                loser_advances_to_slot="b",
            ),
        ]
        self.assertEqual(resolve_bye_chain(nodes), [])


class TestFindNextNodeBracketOrder(SimpleTestCase):
    """``find_next_node`` total order across brackets: the playable predicate is
    byte-identical (both slots filled, not bye, Series not clinched); the ONLY
    change is the tiebreak sort key
    ``(winners<losers<grand_final, bracket_round asc, position asc)``.

    A single-elim-only list (all ``bracket_type="winners"``) collapses to
    ``(bracket_round, position)`` order exactly as today (covered by
    ``TestFindNextNode`` / ``TestFindNextNodeSeries`` above, kept green)."""

    def test_winners_beats_losers_and_grand_final(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _de_node_dict(
                bracket_type="grand_final",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
            ),
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
            ),
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=5,
                team_b_id=6,
                seed_a=5,
                seed_b=6,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual(nxt["bracket_type"], "winners")

    def test_losers_beats_grand_final(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _de_node_dict(
                bracket_type="grand_final",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
            ),
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual(nxt["bracket_type"], "losers")

    def test_within_bracket_lowest_round_position_wins(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
            ),
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_grand_final_returned_when_only_it_is_ready(self) -> None:
        from matches.bracket import find_next_node

        # WB / LB nodes already clinched (Bo1, one win) -> only GF is playable.
        nodes = [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
                wins_a=1,
                winner_id=1,
                series_length=1,
            ),
            _de_node_dict(
                bracket_type="grand_final",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=3,
                seed_a=1,
                seed_b=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual(nxt["bracket_type"], "grand_final")


class TestStageProgressDoubleElim(SimpleTestCase):
    """``stage_progress`` generalized: ``total`` = count of distinct
    ``(bracket_type, bracket_round)`` groups; a group of all byes / all-inert
    counts complete; ``completed`` advances as groups finish. Single-elim
    behaviour is byte-unchanged (every group is ``("winners", r)``), covered by
    ``TestStageProgress`` above (kept green)."""

    def _two_bracket_nodes(
        self,
        *,
        wb_winner: int | None = None,
        lb_winner: int | None = None,
    ) -> list[dict]:
        # One WB group ("winners", 1) and one LB group ("losers", 1), each a
        # single non-bye node.
        return [
            _de_node_dict(
                bracket_type="winners",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
                winner_id=wb_winner,
            ),
            _de_node_dict(
                bracket_type="losers",
                bracket_round=1,
                position=0,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
                winner_id=lb_winner,
            ),
        ]

    def test_empty_returns_zero_zero(self) -> None:
        from matches.bracket import stage_progress

        self.assertEqual(stage_progress([]), (0, 0))

    def test_total_counts_distinct_bracket_type_round_groups(self) -> None:
        from matches.bracket import stage_progress

        _completed, total = stage_progress(self._two_bracket_nodes())
        # One ("winners",1) group + one ("losers",1) group = 2 groups.
        self.assertEqual(total, 2)

    def test_no_winners_completes_zero_groups(self) -> None:
        from matches.bracket import stage_progress

        completed, total = stage_progress(self._two_bracket_nodes())
        self.assertEqual((completed, total), (0, 2))

    def test_one_group_resolved_completes_one(self) -> None:
        from matches.bracket import stage_progress

        completed, total = stage_progress(self._two_bracket_nodes(wb_winner=1))
        self.assertEqual((completed, total), (1, 2))

    def test_both_groups_resolved_completes_all(self) -> None:
        from matches.bracket import stage_progress

        completed, total = stage_progress(
            self._two_bracket_nodes(wb_winner=1, lb_winner=3)
        )
        self.assertEqual((completed, total), (2, 2))

    def test_inert_grand_final_node_counts_complete(self) -> None:
        from matches.bracket import stage_progress

        # An inert auto-resolved GF2 node (winner_id set, never played) makes its
        # ("grand_final", r) group complete via the existing winner_id check.
        nodes = [
            _de_node_dict(
                bracket_type="grand_final",
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
                winner_id=1,
            ),
            _de_node_dict(
                bracket_type="grand_final",
                bracket_round=2,
                position=0,
                team_a_id=1,
                team_b_id=None,
                seed_a=1,
                is_bye=True,
                winner_id=1,
            ),
        ]
        completed, total = stage_progress(nodes)
        # Two grand_final groups (round 1 + round 2), both complete.
        self.assertEqual((completed, total), (2, 2))


# ===========================================================================
# LG-02c — Round robin tournament format (pure-unit)
# ===========================================================================
#
# NEW class appended below (existing classes above are NOT modified — every
# single-elim / double-elim case stays green as a regression guard). Seam
# contract: ``.claude/worktrees/lg-02c-round-robin-seam-contract.md`` §1 /
# §10. The round-robin format adds NO new pure builder and NO new import to
# ``bracket.py`` — the ONLY pure change is the ``_BRACKET_RANK`` dict gaining
# the ``"round_robin": 3`` entry (a deterministic find_next_node tiebreak).
# Every name is imported LAZILY inside each method so its absence (pre-Code-
# landing) isolates the failure to THIS class only and does NOT break the
# existing (passing) classes above at collection time.
#
# RR nodes are FLAT: ``bracket_type="round_robin"``, both slots filled at lock
# time, ``is_bye=False``, ``series_length=1`` (Bo1), ``advances_to`` /
# ``loser_advances_to`` both ``None`` (RR never advances). ``find_next_node`` is
# UNCHANGED — an unplayed RR node (``wins_a=0, wins_b=0``) is playable
# (``series_winner_slot(0, 0, 1) is None``) and a clinched one
# (``series_winner_slot(1, 0, 1) == "a"``) is skipped. The sort key
# ``(_BRACKET_RANK[bracket_type], bracket_round, position)`` orders RR nodes by
# ``(3, matchday, position)`` — deterministic.


def _rr_node_dict(
    *,
    bracket_round: int,
    position: int,
    team_a_id: int,
    team_b_id: int,
    seed_a: int | None = None,
    seed_b: int | None = None,
    winner_id: int | None = None,
    wins_a: int = 0,
    wins_b: int = 0,
) -> dict:
    """A flat round-robin node dict in the post-LG-02c ``_node_to_dict`` shape.

    RR nodes are always ``bracket_type="round_robin"``, both slots filled,
    ``is_bye=False``, ``series_length=1`` (Bo1), and both advance pointers
    ``None``. ``bracket_round`` doubles as the matchday; ``position`` is the
    0-based index within the matchday. Reuses the LG-02c ``_de_node_dict`` key
    set so ``find_next_node`` reads every key it expects.
    """
    return _de_node_dict(
        bracket_type="round_robin",
        bracket_round=bracket_round,
        position=position,
        team_a_id=team_a_id,
        team_b_id=team_b_id,
        seed_a=seed_a,
        seed_b=seed_b,
        is_bye=False,
        winner_id=winner_id,
        wins_a=wins_a,
        wins_b=wins_b,
        series_length=1,
        advances_to=None,
        advances_to_slot=None,
        loser_advances_to=None,
        loser_advances_to_slot=None,
    )


class TestBracketRankRoundRobin(SimpleTestCase):
    """``_BRACKET_RANK["round_robin"] == 3`` + ``find_next_node`` over a flat
    list of RR-only nodes returns the lowest unplayed ``(matchday, position)``
    and skips clinched (Bo1-played) nodes."""

    def test_bracket_rank_has_round_robin_entry_3(self) -> None:
        from matches.bracket import _BRACKET_RANK

        self.assertEqual(_BRACKET_RANK["round_robin"], 3)

    def test_bracket_rank_round_robin_get_does_not_fall_back_to_zero(self) -> None:
        # Defence in depth: the .get(...) lookup find_next_node uses must resolve
        # to 3 for an RR node, never the 0 default.
        from matches.bracket import _BRACKET_RANK

        self.assertEqual(_BRACKET_RANK.get("round_robin", 0), 3)

    def test_returns_lowest_unplayed_matchday_position(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _rr_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=2,
                team_b_id=3,
                seed_a=2,
                seed_b=3,
            ),
            _rr_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=4,
                seed_a=1,
                seed_b=4,
            ),
            _rr_node_dict(
                bracket_round=2,
                position=0,
                team_a_id=1,
                team_b_id=3,
                seed_a=1,
                seed_b=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_skips_clinched_bo1_node(self) -> None:
        from matches.bracket import find_next_node

        # The (1, 0) node already has a Bo1 result (wins_a=1) ⇒ clinched ⇒
        # skipped; the next playable is (1, 1).
        nodes = [
            _rr_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=4,
                seed_a=1,
                seed_b=4,
                wins_a=1,
                winner_id=1,
            ),
            _rr_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=2,
                team_b_id=3,
                seed_a=2,
                seed_b=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 1))

    def test_unplayed_rr_node_is_playable(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _rr_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertIsNotNone(nxt)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (1, 0))

    def test_returns_none_when_every_rr_node_clinched(self) -> None:
        from matches.bracket import find_next_node

        nodes = [
            _rr_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
                wins_a=1,
                winner_id=1,
            ),
            _rr_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
                wins_b=1,
                winner_id=4,
            ),
        ]
        self.assertIsNone(find_next_node(nodes))

    def test_orders_across_matchdays_by_matchday_then_position(self) -> None:
        from matches.bracket import find_next_node

        # Matchday-1 nodes both clinched ⇒ the first playable is the lowest
        # unplayed matchday-2 position.
        nodes = [
            _rr_node_dict(
                bracket_round=2,
                position=1,
                team_a_id=2,
                team_b_id=4,
                seed_a=2,
                seed_b=4,
            ),
            _rr_node_dict(
                bracket_round=2,
                position=0,
                team_a_id=1,
                team_b_id=3,
                seed_a=1,
                seed_b=3,
            ),
            _rr_node_dict(
                bracket_round=1,
                position=0,
                team_a_id=1,
                team_b_id=2,
                seed_a=1,
                seed_b=2,
                wins_a=1,
                winner_id=1,
            ),
            _rr_node_dict(
                bracket_round=1,
                position=1,
                team_a_id=3,
                team_b_id=4,
                seed_a=3,
                seed_b=4,
                wins_a=1,
                winner_id=3,
            ),
        ]
        nxt = find_next_node(nodes)
        self.assertEqual((nxt["bracket_round"], nxt["position"]), (2, 0))


# ===========================================================================
# LG-02c — RR -> Double-elimination finals builder (pure-unit)
# ===========================================================================
#
# NEW class appended below (existing classes above are NOT modified — every
# single-elim / double-elim / round-robin case stays green as a regression
# guard). Seam contract:
# ``.claude/worktrees/lg-02c-rr-de-seam-contract.md`` §"Pure builder spec" /
# §"Test boundary".
#
# ``build_rr_de_finals_bracket(upper_specs, lower_specs)`` is the fused WB+LB+GF
# finals builder for the new ``round_robin_double_elim`` format. It composes
# ``build_bracket`` / ``build_double_elim_bracket`` and constructs
# ``BracketNodeSpec``s — it adds NO new import, so ``TestNoDjangoImportsLeaked``
# above stays green. Every name is imported LAZILY inside each method so its
# absence (pre-Code-landing) isolates the failure to THIS class only and does
# NOT break the existing (passing) classes above at collection time.
#
# Inputs: ``upper_specs`` = WB starters, RR-rank-ordered, seed 1..wb (a power of
# two, wb in {4,8,16}). ``lower_specs`` = LB pre-seeds, RR-rank-ordered, seed
# wb+1..wb+lb (len 0 or wb//2).
#
# When ``lower_specs == []`` the result MUST EQUAL ``build_double_elim_bracket(
# upper_specs)`` (spec-list equality) — the simplest, locked delegation. When
# ``lower_specs`` is non-empty (lb = wb/2) the WB is re-tagged ``winners``,
# LB-R1 slot "a" is pre-filled with the ``lower_specs`` in seed order, each
# WB-R1 node's ``loser_advances_to`` points at the matching LB-R1 slot "b", GF1
# wires into GF2 (Bracket reset), GF1/GF2 are depth 0, there are ZERO ``is_bye``
# nodes, and the LB has ``2*log2(wb) - 1`` rounds.


class TestBuildRrDeFinalsBracket(SimpleTestCase):
    """``build_rr_de_finals_bracket(upper_specs, lower_specs)`` — the fused
    WB+LB+GF finals builder for the ``round_robin_double_elim`` format."""

    def _upper(self, wb: int) -> list:
        """``wb`` WB starters, seed 1..wb, team_id = 100 + seed (RR-rank order
        carried as the Bracket seed)."""
        from matches.bracket import ParticipantSpec

        return [ParticipantSpec(team_id=100 + s, seed=s) for s in range(1, wb + 1)]

    def _lower(self, wb: int, lb: int) -> list:
        """``lb`` LB pre-seeds, seed wb+1..wb+lb, team_id = 100 + seed."""
        from matches.bracket import ParticipantSpec

        return [
            ParticipantSpec(team_id=100 + s, seed=s) for s in range(wb + 1, wb + lb + 1)
        ]

    def _by_type(self, specs: list) -> dict:
        out: dict[str, list] = {"winners": [], "losers": [], "grand_final": []}
        for s in specs:
            out[s.bracket_type].append(s)
        return out

    # -- lower_specs == [] -> EXACT plain-DE delegation -----------------------

    def test_empty_lower_equals_plain_de_wb4(self) -> None:
        from matches.bracket import (
            build_double_elim_bracket,
            build_rr_de_finals_bracket,
        )

        upper = self._upper(4)
        self.assertEqual(
            build_rr_de_finals_bracket(upper, []),
            build_double_elim_bracket(upper),
        )

    def test_empty_lower_equals_plain_de_wb8(self) -> None:
        from matches.bracket import (
            build_double_elim_bracket,
            build_rr_de_finals_bracket,
        )

        upper = self._upper(8)
        self.assertEqual(
            build_rr_de_finals_bracket(upper, []),
            build_double_elim_bracket(upper),
        )

    def test_empty_lower_equals_plain_de_wb16(self) -> None:
        from matches.bracket import (
            build_double_elim_bracket,
            build_rr_de_finals_bracket,
        )

        upper = self._upper(16)
        self.assertEqual(
            build_rr_de_finals_bracket(upper, []),
            build_double_elim_bracket(upper),
        )

    def test_empty_lower_result_has_no_byes_power_of_two(self) -> None:
        # A plain top-wb DE over a power-of-two field has zero byes.
        from matches.bracket import build_rr_de_finals_bracket

        for wb in (4, 8, 16):
            specs = build_rr_de_finals_bracket(self._upper(wb), [])
            self.assertFalse(
                any(s.is_bye for s in specs),
                f"wb={wb} plain-DE delegation must have no byes",
            )

    # -- lower_specs non-empty (lb = wb/2): fused WB+LB -----------------------

    def test_wb_retagged_winners_wb4(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        # The WB is build_bracket re-tagged "winners" — a 4-team WB has 3 nodes.
        self.assertEqual(len(parts["winners"]), 3)
        self.assertTrue(all(s.bracket_type == "winners" for s in parts["winners"]))

    def test_wb_retagged_winners_wb8(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        # An 8-team WB has 7 nodes.
        self.assertEqual(len(parts["winners"]), 7)

    def test_lb_round1_slot_a_prefilled_with_lower_seeds_in_order_wb4(self) -> None:
        # LB-R1 (the lowest losers bracket_round) has wb/2 nodes; slot "a" of
        # each is pre-filled with a lower_spec in seed order (pre-seed wb+1 ->
        # pos 0 slot "a", wb+2 -> pos 1, ...).
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        lower = self._lower(wb, wb // 2)
        specs = build_rr_de_finals_bracket(self._upper(wb), lower)
        parts = self._by_type(specs)
        lb_r1_round = min(s.bracket_round for s in parts["losers"])
        lb_r1 = sorted(
            (s for s in parts["losers"] if s.bracket_round == lb_r1_round),
            key=lambda s: s.position,
        )
        self.assertEqual(len(lb_r1), wb // 2)
        # Each LB-R1 node slot "a" carries the matching pre-seed; slot "b" empty.
        for pos, node in enumerate(lb_r1):
            self.assertEqual(
                node.team_a_id,
                lower[pos].team_id,
                f"LB-R1 pos {pos} slot a should carry pre-seed {lower[pos].seed}",
            )
            self.assertEqual(node.seed_a, lower[pos].seed)
            self.assertIsNone(node.team_b_id, "LB-R1 slot b is empty until a WB drop")
            self.assertIsNone(node.seed_b)

    def test_lb_round1_slot_a_prefilled_wb8(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        lower = self._lower(wb, wb // 2)
        specs = build_rr_de_finals_bracket(self._upper(wb), lower)
        parts = self._by_type(specs)
        lb_r1_round = min(s.bracket_round for s in parts["losers"])
        lb_r1 = sorted(
            (s for s in parts["losers"] if s.bracket_round == lb_r1_round),
            key=lambda s: s.position,
        )
        self.assertEqual(len(lb_r1), wb // 2)
        prefilled = {node.team_a_id for node in lb_r1}
        self.assertEqual(prefilled, {ls.team_id for ls in lower})

    def test_each_wb_r1_loser_advances_to_matching_lb_r1_slot_b(self) -> None:
        # The naive same-position drop: WB-R1 pos i -> LB-R1 pos i, slot "b".
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        wb_r1_round = min(s.bracket_round for s in parts["winners"])
        lb_r1_round = min(s.bracket_round for s in parts["losers"])
        wb_r1 = sorted(
            (s for s in parts["winners"] if s.bracket_round == wb_r1_round),
            key=lambda s: s.position,
        )
        for node in wb_r1:
            self.assertIsNotNone(
                node.loser_advances_to,
                f"WB-R1 pos {node.position} must drop into the LB",
            )
            dest_bracket, dest_round, dest_pos = node.loser_advances_to
            self.assertEqual(dest_bracket, "losers")
            self.assertEqual(dest_round, lb_r1_round)
            self.assertEqual(
                dest_pos,
                node.position,
                "WB-R1 pos i drops into LB-R1 pos i (naive same-position drop)",
            )
            self.assertEqual(node.loser_advances_to_slot, "b")

    def test_wb_r1_drop_count_matches_lb_r1_node_count(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        wb_r1_round = min(s.bracket_round for s in parts["winners"])
        lb_r1_round = min(s.bracket_round for s in parts["losers"])
        wb_r1 = [s for s in parts["winners"] if s.bracket_round == wb_r1_round]
        lb_r1 = [s for s in parts["losers"] if s.bracket_round == lb_r1_round]
        # wb/2 WB-R1 nodes pair exactly with wb/2 LB-R1 nodes.
        self.assertEqual(len(wb_r1), wb // 2)
        self.assertEqual(len(lb_r1), wb // 2)

    # -- Grand final wiring + depth ------------------------------------------

    def test_grand_final_has_two_nodes(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        self.assertEqual(len(parts["grand_final"]), 2)

    def test_gf1_loser_advances_to_gf2(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        # GF1 = the grand_final node that advances_to GF2 (advances_to not None).
        gf1 = next(g for g in parts["grand_final"] if g.advances_to is not None)
        self.assertIsNotNone(gf1.loser_advances_to)
        self.assertEqual(gf1.loser_advances_to[0], "grand_final")

    def test_gf2_is_terminal(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        gf2 = next(g for g in parts["grand_final"] if g.advances_to is None)
        self.assertIsNone(gf2.advances_to)
        self.assertIsNone(gf2.loser_advances_to)

    def test_grand_final_nodes_are_depth_zero(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        for gf in parts["grand_final"]:
            self.assertEqual(gf.depth, 0, "GF1/GF2 are depth 0")

    def test_finals_nodes_are_depth_one(self) -> None:
        # WB-final & LB-final (the highest-round node of each bracket) sit one
        # step below GF1 -> depth 1.
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        wb_final = max(parts["winners"], key=lambda s: s.bracket_round)
        lb_final = max(parts["losers"], key=lambda s: s.bracket_round)
        self.assertEqual(wb_final.depth, 1, "WB final is depth 1")
        self.assertEqual(lb_final.depth, 1, "LB final is depth 1")

    def test_every_spec_carries_an_integer_depth(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        for spec in specs:
            self.assertIsInstance(spec.depth, int, f"{spec} has a non-int depth")

    # -- no byes anywhere -----------------------------------------------------

    def test_no_is_bye_nodes_wb4(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        self.assertFalse(
            any(s.is_bye for s in specs),
            "the RRDE finals are exactly filled — zero is_bye nodes",
        )

    def test_no_is_bye_nodes_wb8(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        self.assertFalse(any(s.is_bye for s in specs))

    # -- LB round count == 2*log2(wb) - 1 ------------------------------------

    def test_lb_round_count_wb4(self) -> None:
        # W = log2(4) = 2 -> LB has 2W - 1 = 3 rounds.
        from matches.bracket import build_rr_de_finals_bracket

        wb = 4
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        lb_rounds = {s.bracket_round for s in parts["losers"]}
        self.assertEqual(len(lb_rounds), 3, "wb=4 LB has 2*log2(4)-1 = 3 rounds")

    def test_lb_round_count_wb8(self) -> None:
        # W = log2(8) = 3 -> LB has 2W - 1 = 5 rounds.
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        parts = self._by_type(specs)
        lb_rounds = {s.bracket_round for s in parts["losers"]}
        self.assertEqual(len(lb_rounds), 5, "wb=8 LB has 2*log2(8)-1 = 5 rounds")

    # -- every spec carries a bracket_type from the locked vocabulary ---------

    def test_every_spec_bracket_type_in_vocabulary(self) -> None:
        from matches.bracket import build_rr_de_finals_bracket

        wb = 8
        specs = build_rr_de_finals_bracket(self._upper(wb), self._lower(wb, wb // 2))
        for spec in specs:
            self.assertIn(spec.bracket_type, ("winners", "losers", "grand_final"))


# ===========================================================================
# LG-02c — Swiss tournament format (pure-unit)
# ===========================================================================
#
# NEW classes appended below (existing classes above are NOT modified — every
# single-elim / double-elim / round-robin / RR->DE case stays green as a
# regression guard). Seam contract:
# ``.claude/worktrees/lg-02c-swiss-seam-contract.md`` (PURE section + TEST
# BOUNDARY). The Swiss format adds TWO pure functions to ``bracket.py``
# (``build_swiss_round`` + ``swiss_buchholz_rerank``) and ONE ``_BRACKET_RANK``
# literal entry (``"swiss": 4``); neither adds a new import, so
# ``TestNoDjangoImportsLeaked`` above stays green. Every name is imported LAZILY
# inside each method so its absence (pre-Code-landing) isolates the failure to
# THESE classes only and does NOT break the existing (passing) classes above at
# collection time.
#
# Swiss nodes are FLAT and edge-less: ``bracket_type="swiss"``,
# ``advances_to=None``, ``loser_advances_to=None``, ``is_bye=False``. The spec
# has NO ``series_length`` field — the persist layer stamps ``series_length=1``
# (Bo1) at create. ``build_swiss_round`` is ONE function for BOTH R1 fold (empty
# ``played_pairs``) and later greedy sweeps (rank order + filled ``played_pairs``,
# with an allow-rematch trailing fallback). ``swiss_buchholz_rerank`` re-ranks
# ``compute_standings`` rows on the locked Swiss ladder via a STABLE sort.


def _fold_order(n: int) -> list[int]:
    """The seed "fold" team-id order the model's ``lock_and_build`` hands the
    builder for R1: sort by seed asc (here seed == i, team_id = 100 + seed),
    split in half, interleave so consecutive pairs are ``seed[i]`` vs
    ``seed[i + n//2]``. Team id == 100 + seed (seeds 1..n)."""
    half = n // 2
    order: list[int] = []
    for i in range(half):
        order.append(100 + (i + 1))  # seed i+1
        order.append(100 + (i + 1 + half))  # seed i+1+half
    return order


def _swiss_seed_by_team(n: int) -> dict[int, int]:
    """team_id (100 + seed) -> Bracket seed, for seeds 1..n."""
    return {100 + s: s for s in range(1, n + 1)}


class TestBuildSwissRound(SimpleTestCase):
    """``build_swiss_round(ranked_team_ids, seed_by_team, played_pairs,
    bracket_round) -> list[BracketNodeSpec]`` — ONE function for R1 fold (empty
    ``played_pairs``) and later greedy sweeps (rank order + filled
    ``played_pairs`` + allow-rematch trailing fallback)."""

    # -- R1 fold for N=4 / 8 / 16: exact seed[i] vs seed[i+N/2] pairing -------

    def _assert_fold_pairing(self, n: int) -> None:
        from matches.bracket import build_swiss_round

        order = _fold_order(n)
        seed_by_team = _swiss_seed_by_team(n)
        specs = build_swiss_round(order, seed_by_team, set(), bracket_round=1)
        # N/2 nodes, one per pairing.
        self.assertEqual(len(specs), n // 2)
        half = n // 2
        # The fold pairing is seed i vs seed i + N/2 (team ids 100+seed).
        expected_pairs = {
            frozenset({100 + (i + 1), 100 + (i + 1 + half)}) for i in range(half)
        }
        got_pairs = {frozenset({s.team_a_id, s.team_b_id}) for s in specs}
        self.assertEqual(got_pairs, expected_pairs)

    def test_r1_fold_n4(self) -> None:
        self._assert_fold_pairing(4)

    def test_r1_fold_n8(self) -> None:
        self._assert_fold_pairing(8)

    def test_r1_fold_n16(self) -> None:
        self._assert_fold_pairing(16)

    # -- flat / edge-less spec fields (no series_length on the spec) ----------

    def test_specs_are_swiss_bracket_type(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        for s in specs:
            self.assertEqual(s.bracket_type, "swiss")

    def test_specs_have_no_advance_edges(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        for s in specs:
            self.assertIsNone(s.advances_to)
            self.assertIsNone(s.advances_to_slot)
            self.assertIsNone(s.loser_advances_to)
            self.assertIsNone(s.loser_advances_to_slot)

    def test_specs_are_not_byes(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        for s in specs:
            self.assertFalse(s.is_bye)

    def test_specs_have_no_winner_preresolved(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        for s in specs:
            self.assertIsNone(s.winner_id)

    def test_spec_has_no_series_length_field(self) -> None:
        # The BracketNodeSpec field list has NO series_length — the node row gets
        # series_length=1 at create. Assert on the spec's actual fields only.
        from dataclasses import fields

        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(4), _swiss_seed_by_team(4), set(), 1)
        spec_field_names = {f.name for f in fields(specs[0])}
        self.assertNotIn("series_length", spec_field_names)

    def test_position_is_zero_based_ascending(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        positions = [s.position for s in specs]
        self.assertEqual(positions, list(range(len(specs))))

    def test_bracket_round_carried_through(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 3)
        for s in specs:
            self.assertEqual(s.bracket_round, 3)

    def test_seed_a_seed_b_from_seed_by_team(self) -> None:
        from matches.bracket import build_swiss_round

        seed_by_team = _swiss_seed_by_team(8)
        specs = build_swiss_round(_fold_order(8), seed_by_team, set(), 1)
        for s in specs:
            self.assertEqual(s.seed_a, seed_by_team[s.team_a_id])
            self.assertEqual(s.seed_b, seed_by_team[s.team_b_id])

    def test_every_team_paired_exactly_once_for_even_n(self) -> None:
        from matches.bracket import build_swiss_round

        specs = build_swiss_round(_fold_order(8), _swiss_seed_by_team(8), set(), 1)
        paired = []
        for s in specs:
            paired.append(s.team_a_id)
            paired.append(s.team_b_id)
        # Every one of the 8 teams appears exactly once across the 4 pairings.
        self.assertEqual(sorted(paired), sorted(_fold_order(8)))

    # -- later-round greedy sweep with a non-empty played_pairs ---------------

    def test_later_round_pairs_unplayed_opponents(self) -> None:
        from matches.bracket import build_swiss_round

        # Standings rank order 101, 102, 103, 104. The top two (101, 102) and the
        # bottom two (103, 104) already played in R1, so the greedy sweep must
        # pair 101 with the next UNPLAYED team (103) and 102 with 104.
        ranked = [101, 102, 103, 104]
        seed_by_team = _swiss_seed_by_team(4)
        played = {frozenset({101, 102}), frozenset({103, 104})}
        specs = build_swiss_round(ranked, seed_by_team, played, bracket_round=2)
        got_pairs = {frozenset({s.team_a_id, s.team_b_id}) for s in specs}
        self.assertEqual(got_pairs, {frozenset({101, 103}), frozenset({102, 104})})

    def test_later_round_keeps_rank_walk_order(self) -> None:
        from matches.bracket import build_swiss_round

        # No prior pairings ⇒ greedy sweep pairs consecutive rank order.
        ranked = [101, 102, 103, 104]
        specs = build_swiss_round(ranked, _swiss_seed_by_team(4), set(), 2)
        got_pairs = {frozenset({s.team_a_id, s.team_b_id}) for s in specs}
        self.assertEqual(got_pairs, {frozenset({101, 102}), frozenset({103, 104})})

    # -- allow-rematch trailing fallback --------------------------------------

    def test_allow_rematch_when_trailing_teams_force_a_replay(self) -> None:
        from matches.bracket import build_swiss_round

        # 101 has already played BOTH 102 and 103; the only remaining unpaired
        # team for 101 after the sweep is one it has already played. The function
        # must ALLOW the rematch (no crash, no dropped team for even N).
        ranked = [101, 102, 103, 104]
        played = {
            frozenset({101, 102}),
            frozenset({101, 103}),
            frozenset({104, 102}),  # 104 has played 102
            frozenset({104, 103}),  # 104 has played 103
        }
        specs = build_swiss_round(ranked, _swiss_seed_by_team(4), played, 3)
        # Even N=4 ⇒ exactly 2 pairings, no team dropped.
        self.assertEqual(len(specs), 2)
        paired = []
        for s in specs:
            paired.append(s.team_a_id)
            paired.append(s.team_b_id)
        self.assertEqual(sorted(paired), [101, 102, 103, 104])

    def test_no_crash_and_no_dropped_team_on_rematch_fallback(self) -> None:
        from matches.bracket import build_swiss_round

        ranked = [101, 102, 103, 104]
        # Force a fully-saturated graph: every pair has played.
        played = {
            frozenset({101, 102}),
            frozenset({101, 103}),
            frozenset({101, 104}),
            frozenset({102, 103}),
            frozenset({102, 104}),
            frozenset({103, 104}),
        }
        specs = build_swiss_round(ranked, _swiss_seed_by_team(4), played, 4)
        self.assertEqual(len(specs), 2)
        paired = sorted(tid for s in specs for tid in (s.team_a_id, s.team_b_id))
        self.assertEqual(paired, [101, 102, 103, 104])


class TestSwissBuchholzRerank(SimpleTestCase):
    """``swiss_buchholz_rerank(rows, opponents_by_team) -> list[StandingsRow]``
    — re-sorts ``compute_standings`` rows on the locked Swiss ladder
    (``league_points desc -> Buchholz desc -> round_wins desc -> total_score
    desc -> team_name asc``) via a STABLE sort, with ``rank`` renumbered 1-based
    dense and every other field preserved. ORDERING-ONLY: no Buchholz value
    leaks into the row."""

    def _row(
        self,
        *,
        team_id: int,
        league_points: int = 0,
        round_wins: int = 0,
        total_score: int = 0,
        rank: int = 0,
    ):
        """A StandingsRow with the 17 fields populated — the non-ladder fields
        carry distinct sentinel values so we can prove they survive verbatim."""
        from matches.standings import StandingsRow

        return StandingsRow(
            team_id=team_id,
            matches_played=team_id,  # sentinel
            wins=team_id,  # sentinel
            losses=team_id,  # sentinel
            ties=team_id,  # sentinel
            league_points=league_points,
            round_wins=round_wins,
            total_score=total_score,
            rank=rank,
            match_streak=("W", team_id),  # sentinel
            match_l5=(team_id, 0, 0),  # sentinel
            round_streak=("L", team_id),  # sentinel
            round_l5=(0, team_id, 0),  # sentinel
            red_wlt=(team_id, 0, 0),  # sentinel
            blue_wlt=(0, team_id, 0),  # sentinel
            red_points_for=team_id,  # sentinel
            blue_points_for=team_id,  # sentinel
        )

    def test_empty_input_returns_empty(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        self.assertEqual(swiss_buchholz_rerank([], {}), [])

    def test_higher_buchholz_breaks_equal_league_points_tie(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        # A and B both have 3 league points; A's opponents have more points
        # (higher Buchholz) so A ranks ahead of B.
        a = self._row(team_id=1, league_points=3)
        b = self._row(team_id=2, league_points=3)
        opp_strong = self._row(team_id=3, league_points=6)
        opp_weak = self._row(team_id=4, league_points=0)
        rows = [a, b, opp_strong, opp_weak]
        opponents = {1: [3], 2: [4], 3: [1], 4: [2]}
        out = swiss_buchholz_rerank(rows, opponents)
        # A (team 1) ranks ahead of B (team 2) on Buchholz.
        rank_by_team = {r.team_id: r.rank for r in out}
        self.assertLess(rank_by_team[1], rank_by_team[2])

    def test_round_wins_lower_tiebreak(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        # Equal league_points AND equal Buchholz (opponents have equal points);
        # round_wins breaks the tie.
        a = self._row(team_id=1, league_points=3, round_wins=5)
        b = self._row(team_id=2, league_points=3, round_wins=1)
        opp_a = self._row(team_id=3, league_points=3)
        opp_b = self._row(team_id=4, league_points=3)
        rows = [a, b, opp_a, opp_b]
        opponents = {1: [3], 2: [4], 3: [1], 4: [2]}
        out = swiss_buchholz_rerank(rows, opponents)
        rank_by_team = {r.team_id: r.rank for r in out}
        self.assertLess(rank_by_team[1], rank_by_team[2])

    def test_total_score_lower_tiebreak(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        # Equal league_points / Buchholz / round_wins; total_score breaks it.
        a = self._row(team_id=1, league_points=3, round_wins=2, total_score=900)
        b = self._row(team_id=2, league_points=3, round_wins=2, total_score=100)
        opp_a = self._row(team_id=3, league_points=3)
        opp_b = self._row(team_id=4, league_points=3)
        rows = [a, b, opp_a, opp_b]
        opponents = {1: [3], 2: [4], 3: [1], 4: [2]}
        out = swiss_buchholz_rerank(rows, opponents)
        rank_by_team = {r.team_id: r.rank for r in out}
        self.assertLess(rank_by_team[1], rank_by_team[2])

    def test_team_name_asc_survives_via_stable_sort_on_preordered_input(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        # team_name is NOT a StandingsRow field: the input rows are already in
        # compute_standings' final order (ending team_name asc). Two fully-tied
        # rows must keep their INPUT order under the stable sort — so a pre-ordered
        # input survives as the final tiebreak.
        a = self._row(team_id=1, league_points=3, round_wins=2, total_score=500)
        b = self._row(team_id=2, league_points=3, round_wins=2, total_score=500)
        opp_a = self._row(team_id=3, league_points=3)
        opp_b = self._row(team_id=4, league_points=3)
        # a precedes b in the input (i.e. "team_name asc" already applied).
        rows = [a, b, opp_a, opp_b]
        opponents = {1: [3], 2: [4], 3: [1], 4: [2]}
        out = swiss_buchholz_rerank(rows, opponents)
        rank_by_team = {r.team_id: r.rank for r in out}
        # The pre-existing order (a before b) survives the stable sort.
        self.assertLess(rank_by_team[1], rank_by_team[2])

    def test_rank_renumbered_one_based_dense(self) -> None:
        from matches.bracket import swiss_buchholz_rerank

        rows = [
            self._row(team_id=1, league_points=0, rank=99),
            self._row(team_id=2, league_points=6, rank=99),
            self._row(team_id=3, league_points=3, rank=99),
        ]
        out = swiss_buchholz_rerank(rows, {})
        ranks = [r.rank for r in out]
        self.assertEqual(ranks, [1, 2, 3])

    def test_every_returned_row_is_a_standings_row(self) -> None:
        from matches.bracket import swiss_buchholz_rerank
        from matches.standings import StandingsRow

        rows = [self._row(team_id=1, league_points=3)]
        out = swiss_buchholz_rerank(rows, {1: []})
        for r in out:
            self.assertIsInstance(r, StandingsRow)

    def test_all_17_fields_preserved_except_rank(self) -> None:
        from dataclasses import fields

        from matches.bracket import swiss_buchholz_rerank

        original = self._row(team_id=7, league_points=3, round_wins=4, total_score=50)
        out = swiss_buchholz_rerank([original], {7: []})
        result = out[0]
        # 17 fields total; every field except rank is byte-identical to the input.
        all_field_names = {f.name for f in fields(result)}
        self.assertEqual(len(all_field_names), 17)
        for name in all_field_names:
            if name == "rank":
                continue
            self.assertEqual(
                getattr(result, name),
                getattr(original, name),
                f"field {name!r} must survive the re-rank verbatim",
            )
        # rank is renumbered 1-based (single row -> 1).
        self.assertEqual(result.rank, 1)

    def test_no_buchholz_value_leaks_into_the_row(self) -> None:
        # ORDERING-ONLY: the row dataclass still has exactly its 17 fields — no
        # extra Buchholz attribute is attached.
        from dataclasses import fields

        from matches.bracket import swiss_buchholz_rerank

        out = swiss_buchholz_rerank([self._row(team_id=1, league_points=3)], {1: []})
        self.assertEqual(len({f.name for f in fields(out[0])}), 17)
        self.assertFalse(hasattr(out[0], "buchholz"))


class TestBracketRankSwiss(SimpleTestCase):
    """``_BRACKET_RANK["swiss"] == 4`` — the 5th entry, slotting Swiss after
    round_robin (rank 3) in ``find_next_node``'s deterministic tiebreak."""

    def test_bracket_rank_has_swiss_entry_4(self) -> None:
        from matches.bracket import _BRACKET_RANK

        self.assertEqual(_BRACKET_RANK["swiss"], 4)

    def test_bracket_rank_swiss_get_does_not_fall_back_to_zero(self) -> None:
        from matches.bracket import _BRACKET_RANK

        self.assertEqual(_BRACKET_RANK.get("swiss", 0), 4)


# ---------------------------------------------------------------------------
# CONF-04 - the keyword-only ``minimum`` participant floor
# ---------------------------------------------------------------------------
#
# Seam contract ``.claude/worktrees/conf-04-seam-contract.md`` §7.1 / §11.4;
# rationale in
# [ADR-0037](../../docs/adr/0037-worlds-is-a-derived-season-phase.md).
#
# The ``len(participants) < 4`` guard becomes a keyword-only ``minimum``
# defaulting to 4. The maths below four was already correct - it was the
# inherited sandbox-form policy that forbade it - so ``minimum=2`` simply lets
# a two-Team Worlds field build its single final node.
#
# THREE invariants are pinned here (contract §12 item 3):
#   1. the DEFAULT is unchanged: ``n = 3`` still raises, with the message text
#      byte-identical (deliberately NOT f-stringified with ``minimum``);
#   2. ``minimum`` is KEYWORD-ONLY, so no positional call site can drift;
#   3. ``build_double_elim_bracket`` FORWARDS ``minimum`` into its internal
#      ``build_bracket`` call - forgetting the forward makes a sub-4 DE build
#      raise from the INNER call, which is invisible from the outer guard.
#
# ``Tournament.lock_and_build(minimum=...)`` needs a DB and therefore lives in
# ``test_worlds_tournament.py``, not here (this file is ``SimpleTestCase``).
#
# Appended as a NEW class; no existing class above is modified.


_MINIMUM_MESSAGE = "A tournament requires at least 4 participants."


class TestBuilderMinimumFloor(SimpleTestCase):
    """CONF-04 - ``build_bracket`` / ``build_double_elim_bracket``'s
    keyword-only ``minimum`` floor. Pure, no DB."""

    # -- 1. the default is byte-identical ---------------------------------

    def test_default_still_rejects_three_participants(self) -> None:
        with self.assertRaises(ValueError):
            build_bracket(_participants(3))

    def test_default_rejection_message_is_unchanged(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            build_bracket(_participants(3))
        self.assertEqual(str(ctx.exception), _MINIMUM_MESSAGE)

    def test_default_still_accepts_four_participants(self) -> None:
        specs = build_bracket(_participants(4))
        self.assertEqual(max(spec.bracket_round for spec in specs), 2)

    def test_message_text_is_unchanged_even_when_minimum_is_not_four(self) -> None:
        # Deliberately NOT f-stringified: the literal is pinned by callers and
        # by this assertion (contract §7.1).
        with self.assertRaises(ValueError) as ctx:
            build_bracket(_participants(1), minimum=2)
        self.assertEqual(str(ctx.exception), _MINIMUM_MESSAGE)

    # -- 2. keyword-only ---------------------------------------------------

    def test_minimum_is_keyword_only_on_build_bracket(self) -> None:
        with self.assertRaises(TypeError):
            build_bracket(_participants(3), 2)  # type: ignore[misc]

    def test_minimum_is_keyword_only_on_build_double_elim_bracket(self) -> None:
        from matches.bracket import build_double_elim_bracket

        with self.assertRaises(TypeError):
            build_double_elim_bracket(_participants(3), 2)  # type: ignore[misc]

    # -- 3. minimum=2 accepts n = 2: ONE node, ONE round -------------------

    def test_minimum_two_accepts_two_participants(self) -> None:
        specs = build_bracket(_participants(2), minimum=2)
        self.assertEqual(len(specs), 1, "n = 2 is a size-2 bracket: a single node")
        self.assertEqual(max(spec.bracket_round for spec in specs), 1)

    def test_the_single_node_of_a_two_participant_bracket_is_the_final(self) -> None:
        (node,) = build_bracket(_participants(2), minimum=2)
        self.assertEqual((node.bracket_round, node.position), (1, 0))
        self.assertIsNone(node.advances_to, "the final advances nowhere")
        self.assertFalse(node.is_bye)
        self.assertIsNone(node.winner_id, "the final is unresolved at build time")
        self.assertEqual({node.team_a_id, node.team_b_id}, {101, 102})

    def test_two_participant_bracket_has_no_byes(self) -> None:
        specs = build_bracket(_participants(2), minimum=2)
        self.assertEqual(sum(1 for spec in specs if spec.is_bye), 0)

    # -- 4. minimum=2 accepts n = 3: size 4, top seed byes into the final ---

    def test_minimum_two_accepts_three_participants_as_a_size_four_bracket(
        self,
    ) -> None:
        specs = build_bracket(_participants(3), minimum=2)
        self.assertEqual(len(specs), 3, "size-4 tree: 2 round-1 nodes + the final")
        self.assertEqual(max(spec.bracket_round for spec in specs), 2)

    def test_three_participant_bracket_gives_the_top_seed_a_single_bye(self) -> None:
        specs = build_bracket(_participants(3), minimum=2)
        byes = [spec for spec in specs if spec.is_bye]
        self.assertEqual(len(byes), 1, "size - n == 1 bye")
        # The top seed's team id is 101 by ``_participants``' construction.
        self.assertEqual(byes[0].team_a_id, 101)
        self.assertEqual(
            byes[0].winner_id, 101, "a bye node is pre-resolved at build time"
        )

    def test_three_participant_bye_is_a_round_one_node(self) -> None:
        specs = build_bracket(_participants(3), minimum=2)
        (bye,) = [spec for spec in specs if spec.is_bye]
        self.assertEqual(bye.bracket_round, 1)

    # -- 5. minimum=2 leaves n >= 4 untouched ------------------------------

    def test_minimum_two_does_not_change_a_four_participant_bracket(self) -> None:
        default_specs = build_bracket(_participants(4))
        floored_specs = build_bracket(_participants(4), minimum=2)
        self.assertEqual(default_specs, floored_specs)

    def test_minimum_two_does_not_change_a_five_participant_bracket(self) -> None:
        self.assertEqual(
            build_bracket(_participants(5)),
            build_bracket(_participants(5), minimum=2),
        )

    # -- 6. the DE forward -------------------------------------------------

    def test_double_elim_default_still_rejects_three_participants(self) -> None:
        from matches.bracket import build_double_elim_bracket

        with self.assertRaises(ValueError) as ctx:
            build_double_elim_bracket(_participants(3))
        self.assertEqual(str(ctx.exception), _MINIMUM_MESSAGE)

    def test_double_elim_forwards_minimum_into_its_inner_build_bracket(self) -> None:
        """The load-bearing forward (contract §7.1). Without
        ``build_bracket(participants, minimum=minimum)`` the outer guard passes
        and the INNER call raises - a failure the outer guard cannot show."""
        from matches.bracket import build_double_elim_bracket

        specs = build_double_elim_bracket(_participants(3), minimum=2)
        self.assertTrue(specs, "a sub-4 DE build must not raise from the inner call")
        self.assertIn("winners", {spec.bracket_type for spec in specs})

    def test_double_elim_at_three_builds_all_three_bracket_types(self) -> None:
        from matches.bracket import build_double_elim_bracket

        specs = build_double_elim_bracket(_participants(3), minimum=2)
        self.assertEqual(
            {spec.bracket_type for spec in specs},
            {"winners", "losers", "grand_final"},
        )

    def test_double_elim_winners_tree_matches_the_forwarded_single_elim_tree(
        self,
    ) -> None:
        from matches.bracket import build_double_elim_bracket

        de_winners = [
            (spec.bracket_round, spec.position, spec.team_a_id, spec.team_b_id)
            for spec in build_double_elim_bracket(_participants(3), minimum=2)
            if spec.bracket_type == "winners"
        ]
        se = [
            (spec.bracket_round, spec.position, spec.team_a_id, spec.team_b_id)
            for spec in build_bracket(_participants(3), minimum=2)
        ]
        self.assertEqual(sorted(de_winners), sorted(se))

    def test_double_elim_minimum_two_does_not_change_a_four_participant_build(
        self,
    ) -> None:
        from matches.bracket import build_double_elim_bracket

        self.assertEqual(
            build_double_elim_bracket(_de_participants(4)),
            build_double_elim_bracket(_de_participants(4), minimum=2),
        )

    # -- 7. minimum still guards below itself ------------------------------

    def test_minimum_two_still_rejects_a_single_participant(self) -> None:
        with self.assertRaises(ValueError):
            build_bracket(_participants(1), minimum=2)

    def test_minimum_two_still_rejects_an_empty_field(self) -> None:
        with self.assertRaises(ValueError):
            build_bracket([], minimum=2)

    def test_duplicate_seeds_still_raise_under_a_lowered_minimum(self) -> None:
        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=102, seed=1),
        ]
        with self.assertRaises(ValueError):
            build_bracket(dup, minimum=2)

    def test_duplicate_team_ids_still_raise_under_a_lowered_minimum(self) -> None:
        dup = [
            ParticipantSpec(team_id=101, seed=1),
            ParticipantSpec(team_id=101, seed=2),
        ]
        with self.assertRaises(ValueError):
            build_bracket(dup, minimum=2)
