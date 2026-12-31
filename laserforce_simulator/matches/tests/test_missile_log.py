"""Tests for the missile usage log (RES-03): the legacy missile event split into
``locking`` / ``missiled`` plus friendly-fire metadata and the legacy-literal
guard, together with the missile-log stats surface.
"""

from __future__ import annotations

import pathlib
import random
import re
from unittest.mock import patch

import pytest

from matches.simulation import BatchSimulator
from matches.tests.conftest import make_team_with_slots

# Production-source extensions scanned by the legacy-literal guard (test #13).
# Listed at module top so a future reader can see the scope at a glance.
_SCANNED_EXTENSIONS: tuple[str, ...] = (".py", ".html")

# Files exempt from the legacy-literal guard: this spec itself, plus any
# existing tests documenting the historical bug. Path components are matched
# against the file's resolved path parts so this is OS-independent.
_GUARD_EXEMPT_BASENAMES: frozenset[str] = frozenset(
    {
        "test_missile_log.py",
    }
)

# Directories never scanned by the guard.
_GUARD_SKIP_DIRS: frozenset[str] = frozenset(
    {
        "__pycache__",
        "staticfiles",
        "media",
        "migrations",
    }
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _project_root() -> pathlib.Path:
    """Return the ``laserforce_simulator/`` package root (the Django project
    package, i.e. the directory that contains ``manage.py``'s siblings —
    ``matches/``, ``teams/``, ``core/``, ``templates/``).
    """
    # This file lives at laserforce_simulator/matches/tests/THIS_FILE.
    here = pathlib.Path(__file__).resolve()
    return here.parents[2]


def _simulate_round_log(seed: int = 42, ticks: int = 1200) -> list[dict]:
    """Run a short deterministic round and return its in-memory event log.

    Rosters are built from ``make_team_with_slots`` and include a Heavy on
    each side (the role with missiles), so missile activity is likely. The
    fixed seed keeps the log reproducible.
    """
    red, _ = make_team_with_slots("Res03Red")
    blue, _ = make_team_with_slots("Res03Blue")
    red_roster = list(red.active_roster)
    blue_roster = list(blue.active_roster)

    random.seed(seed)
    sim = BatchSimulator()
    event_log: list[dict] = []
    with patch.object(BatchSimulator, "ROUND_TICKS", ticks):
        sim._simulate_round(red_roster, blue_roster, event_log=event_log)
    return event_log


def _missile_subset(event_log: list[dict]) -> list[tuple]:
    """Return a stable tuple list of just the ``locking`` / ``missiled`` /
    ``lock_cancelled`` (MECH-21) events for determinism comparison (test #15).
    """
    out: list[tuple] = []
    for ev in event_log:
        if ev.get("event_type") in ("locking", "missiled", "lock_cancelled"):
            out.append(
                (
                    ev.get("event_type"),
                    ev.get("timestamp"),
                    # metadata dict is hashed via sorted repr
                    repr(sorted((ev.get("metadata") or {}).items())),
                )
            )
    return out


# ---------------------------------------------------------------------------
# Section 1 — Event split: locking + missiled
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRes03MissileEventSplit:
    """The legacy ``event_type="missile"`` is split into ``locking`` and
    ``missiled``. These tests pin both halves of the split.
    """

    # bug-class: happy path
    def test_missile_fire_emits_locking_event(self):
        """A missile attempt produces an ``event_type="locking"`` row at the
        tick of fire. The legacy ``"missile"`` event_type must not be used.
        """
        log = _simulate_round_log(seed=42, ticks=1500)
        lockings = [e for e in log if e.get("event_type") == "locking"]
        legacy = [e for e in log if e.get("event_type") == "missile"]
        assert (
            not legacy
        ), f"legacy 'missile' event_type must be gone; got {len(legacy)} rows"
        assert lockings, (
            "RES-03 requires a 'locking' event at missile fire; none emitted "
            "in fixture round — splitter not implemented"
        )

    # bug-class: happy path
    def test_missile_resolution_emits_missiled_event_with_result(self):
        """A launched missile produces an ``event_type="missiled"`` row whose
        ``metadata["result"]`` is ``"hit"``.

        MECH-21 (ADR-0050): a launched missile always hits; a dodge is a
        ``lock_cancelled`` row, so ``"miss"`` is no longer a legal result.
        """
        log = _simulate_round_log(seed=42, ticks=1500)
        missileds = [e for e in log if e.get("event_type") == "missiled"]
        assert missileds, (
            "RES-03 requires a 'missiled' resolution event; none emitted in "
            "fixture round — splitter not implemented"
        )
        for ev in missileds:
            md = ev.get("metadata") or {}
            assert "result" in md, (
                f"missiled event must carry metadata['result']; got " f"metadata={md!r}"
            )
            assert (
                md["result"] == "hit"
            ), f"missiled metadata['result']={md['result']!r} must be 'hit'"

    # bug-class: happy path
    def test_missiled_event_metadata_carries_actor_and_target_roles(self):
        """Each ``missiled`` event carries ``actor_role`` and ``target_role``
        so the missile-log row can render both columns without a DB join.
        """
        log = _simulate_round_log(seed=42, ticks=1500)
        missileds = [e for e in log if e.get("event_type") == "missiled"]
        assert missileds, "fixture produced no missiled events"
        for ev in missileds:
            md = ev.get("metadata") or {}
            assert isinstance(md.get("actor_role"), str) and md["actor_role"], (
                f"missiled metadata['actor_role'] must be a non-empty str; "
                f"got {md.get('actor_role')!r}"
            )
            assert isinstance(md.get("target_role"), str) and md["target_role"], (
                f"missiled metadata['target_role'] must be a non-empty str; "
                f"got {md.get('target_role')!r}"
            )


# ---------------------------------------------------------------------------
# Section 2 — Friendly fire flag
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRes03FriendlyFireFlag:
    """``metadata["friendly_fire"]: bool`` is server-emitted on every
    ``missiled`` event. The view does not derive it; the simulator does.
    """

    # bug-class: happy path
    def test_missiled_event_metadata_has_friendly_fire_bool(self):
        """Every ``missiled`` event carries an explicit ``friendly_fire``
        bool — never missing, never None.
        """
        log = _simulate_round_log(seed=42, ticks=1500)
        missileds = [e for e in log if e.get("event_type") == "missiled"]
        assert missileds, "fixture produced no missiled events"
        for ev in missileds:
            md = ev.get("metadata") or {}
            assert "friendly_fire" in md, (
                f"missiled event missing metadata['friendly_fire']; got "
                f"metadata keys={sorted(md.keys())!r}"
            )
            assert isinstance(md["friendly_fire"], bool), (
                f"metadata['friendly_fire']={md['friendly_fire']!r} must be "
                f"bool, not {type(md['friendly_fire']).__name__}"
            )

    # bug-class: edge case
    def test_friendly_fire_true_iff_actor_team_equals_target_team(self):
        """``friendly_fire`` matches the team-equality predicate exactly.

        Drives the missile-resolution helper directly with hand-built
        ``PlayerState``s so both same-team and cross-team cases are forced.
        """
        from matches.sim_helpers.player_state import PlayerState

        def _ps(team_color: str, role: str = "heavy") -> PlayerState:
            return PlayerState(
                tag_id=f"{team_color}_{role}",
                name=f"{team_color} {role}",
                team_color=team_color,
                role=role,
                accuracy=50,
                survival=0,
                player_awareness=50,
                starting_lives=10,
                starting_shots=20,
                final_lives=10,
                final_shots=20,
                final_missiles=5,
            )

        sim = BatchSimulator()

        from matches.sim_helpers.event_log import EventLog
        from matches.sim_helpers.round_context import RoundContext

        # Cross-team — friendly_fire should be False.
        attacker_x = _ps("red")
        defender_x = _ps("blue", role="scout")
        ctx_x = RoundContext(events=EventLog(persist=True))
        sim._complete_missile(attacker_x, defender_x, second=10, ctx=ctx_x)
        missileds_x = [
            e for e in ctx_x.events.entries if e.get("event_type") == "missiled"
        ]
        assert (
            missileds_x
        ), "no missiled event emitted for cross-team missile resolution"
        assert (
            missileds_x[0]["metadata"]["friendly_fire"] is False
        ), "cross-team missile must set friendly_fire=False"

        # Same-team — friendly_fire should be True.
        attacker_f = _ps("red")
        defender_f = _ps("red", role="scout")
        ctx_f = RoundContext(events=EventLog(persist=True))
        sim._complete_missile(attacker_f, defender_f, second=10, ctx=ctx_f)
        missileds_f = [
            e for e in ctx_f.events.entries if e.get("event_type") == "missiled"
        ]
        assert missileds_f, "no missiled event emitted for same-team missile resolution"
        assert (
            missileds_f[0]["metadata"]["friendly_fire"] is True
        ), "same-team missile must set friendly_fire=True"


class TestMissileCostsOneMissile:
    """CAL #560: a landed missile costs exactly one missile.

    The completion used to take a second one on top of the lock start's, so a
    hit cost two: a player with five missiles could land at most three.
    MECH-21 (ADR-0050) moved the one spend to the launch (``_complete_missile``),
    so the lock start spends nothing and the launch spends exactly one.
    """

    @staticmethod
    def _ps(team_color: str, role: str):
        from matches.sim_helpers.player_state import PlayerState

        return PlayerState(
            tag_id=f"{team_color}_{role}",
            name=f"{team_color} {role}",
            team_color=team_color,
            role=role,
            accuracy=50,
            survival=0,
            player_awareness=50,
            starting_lives=10,
            starting_shots=20,
            final_lives=10,
            final_shots=20,
            final_missiles=5,
        )

    def test_landed_missile_consumes_exactly_one(self) -> None:
        from matches.sim_helpers.combat import start_missile_lock
        from matches.sim_helpers.event_log import EventLog
        from matches.sim_helpers.round_context import RoundContext

        attacker = self._ps("red", "commander")
        defender = self._ps("blue", "scout")
        ctx = RoundContext(events=EventLog(persist=True))

        lock = start_missile_lock(attacker, defender, 10, None, ctx=ctx)
        assert lock is not None
        assert attacker.final_missiles == 5, "MECH-21: the lock start spends nothing"

        BatchSimulator()._complete_missile(attacker, defender, 12, ctx=ctx)

        assert attacker.counters.missiles_landed == 1
        assert attacker.final_missiles == 4, "the launch spends exactly one"

    def test_five_missiles_can_all_land(self) -> None:
        from matches.sim_helpers.combat import start_missile_lock
        from matches.sim_helpers.event_log import EventLog
        from matches.sim_helpers.round_context import RoundContext

        attacker = self._ps("red", "heavy")
        ctx = RoundContext(events=EventLog(persist=True))
        sim = BatchSimulator()
        for n in range(5):
            defender = self._ps("blue", "scout")
            tick = 10 * (n + 1)
            assert start_missile_lock(attacker, defender, tick, None, ctx=ctx)
            # MECH-21: the tick loop removes a launching lock before
            # _complete_missile; mirror it so the next lock is not a retarget.
            del ctx.missile_locks[attacker.player_id]
            sim._complete_missile(attacker, defender, tick + 2, ctx=ctx)

        assert attacker.counters.missiles_landed == 5
        assert attacker.final_missiles == 0


# ---------------------------------------------------------------------------
# Section 3 — Tick semantics
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRes03TickSemantics:
    """Per TIME-01 / ADR-0001 every persisted timestamp is a tick (1 tick =
    0.5 s). The missile-log template divides by 2 to render mm:ss.
    """

    # bug-class: tick-vs-seconds
    def test_locking_and_missiled_timestamps_are_ticks(self):
        """Locking and missiled events ride the same tick cursor the rest of
        the simulator uses. The assertion: every timestamp is an int in the
        legal tick range ``[0, BatchSimulator.ROUND_TICKS]``.
        """
        ticks = 1200
        log = _simulate_round_log(seed=42, ticks=ticks)
        relevant = [e for e in log if e.get("event_type") in ("locking", "missiled")]
        assert relevant, "fixture produced no locking/missiled events"
        for ev in relevant:
            ts = ev.get("timestamp")
            assert isinstance(ts, int), (
                f"{ev.get('event_type')!r} timestamp={ts!r} must be int "
                f"(ticks per TIME-01), got {type(ts).__name__}"
            )
            assert 0 <= ts <= ticks, (
                f"{ev.get('event_type')!r} timestamp={ts!r} out of legal tick "
                f"range [0, {ticks}]"
            )


# ---------------------------------------------------------------------------
# Section 4 — Down / respawn semantics
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRes03DownAndRespawn:
    """If the locking actor is eliminated before the missile resolves, no
    ``missiled`` event fires (mirrors MECH-05 nuke cancellation).
    """

    # bug-class: Down/respawn
    def test_locking_actor_eliminated_before_resolution_emits_no_missiled(self):
        """Start a lock, eliminate the attacker before the resolution tick,
        and confirm the resolution tick does NOT produce a ``missiled``
        event. The ``locking`` event remains in the log.
        """
        from matches.sim_helpers.combat import start_missile_lock
        from matches.sim_helpers.down import record_down
        from matches.sim_helpers.player_state import PlayerState

        attacker = PlayerState(
            tag_id="red_heavy",
            name="red heavy",
            team_color="red",
            role="heavy",
            accuracy=50,
            survival=0,
            player_awareness=50,
            starting_lives=10,
            starting_shots=20,
            final_lives=10,
            final_shots=20,
            final_missiles=5,
        )
        defender = PlayerState(
            tag_id="blue_scout",
            name="blue scout",
            team_color="blue",
            role="scout",
            accuracy=50,
            survival=0,
            player_awareness=50,
            starting_lives=10,
            starting_shots=20,
            final_lives=10,
            final_shots=20,
        )

        # The simulator must emit a 'locking' event at lock start; routing
        # the emit through the start_missile_lock helper is the natural seam.
        # EventLog candidate: ctx.events.locking is the verb that emits.
        from matches.sim_helpers.event_log import EventLog
        from matches.sim_helpers.round_context import RoundContext

        ctx = RoundContext(events=EventLog(persist=True))
        log = ctx.events.entries  # transitional shim; same list for asserts
        lock = start_missile_lock(attacker, defender, second=10, ctx=ctx)
        assert lock is not None, "lock setup failed — adjust fixture state"
        # MECH-21: the elimination goes through record_down, which ends the
        # lock with ``lock_cancelled reason=out`` at the Down tick; the tick
        # loop then has no lock left to launch. (tick_missile_lock no longer
        # reads lives, so the old direct tick-and-"miss" path is gone.)
        attacker.final_lives = 0
        record_down(attacker, 11, ctx)
        sim = BatchSimulator()
        for tick in range(11, 14):
            sim._advance_missile_locks(tick, ctx)

        lockings = [e for e in log if e.get("event_type") == "locking"]
        missileds = [e for e in log if e.get("event_type") == "missiled"]
        cancels = [e for e in log if e.get("event_type") == "lock_cancelled"]
        assert lockings, "the locking event must survive even when attacker dies"
        assert not missileds, (
            "no missiled event must fire when the locking actor was "
            f"eliminated before resolution; got {missileds!r}"
        )
        assert [(e["timestamp"], e["metadata"]["reason"]) for e in cancels] == [
            (11, "out")
        ]

    # bug-class: Down/respawn
    def test_missiled_event_clears_actor_missile_lock_state(self):
        """When a missile resolves (hit or miss) the actor's pending-lock
        bookkeeping is cleared on the same tick — a subsequent down on the
        actor must NOT cause a second resolution.
        """
        from matches.sim_helpers.player_state import PlayerState

        attacker = PlayerState(
            tag_id="red_heavy",
            name="red heavy",
            team_color="red",
            role="heavy",
            accuracy=50,
            survival=0,
            player_awareness=50,
            starting_lives=10,
            starting_shots=20,
            final_lives=10,
            final_shots=20,
            final_missiles=5,
        )
        defender = PlayerState(
            tag_id="blue_scout",
            name="blue scout",
            team_color="blue",
            role="scout",
            accuracy=50,
            survival=0,
            player_awareness=50,
            starting_lives=10,
            starting_shots=20,
            final_lives=10,
            final_shots=20,
        )
        from matches.sim_helpers.event_log import EventLog
        from matches.sim_helpers.round_context import RoundContext

        ctx = RoundContext(events=EventLog(persist=True))
        log = ctx.events.entries  # alias the live list for the legacy asserts
        sim = BatchSimulator()
        sim._complete_missile(attacker, defender, second=20, ctx=ctx)
        first = [e for e in log if e.get("event_type") == "missiled"]
        assert first, "first resolution must emit a missiled event"
        # Forcing a Down on the attacker should NOT re-emit a missiled row.
        from matches.sim_helpers.down import record_down

        record_down(attacker, 25, ctx=None)
        second_log = [
            e
            for e in log
            if e.get("event_type") == "missiled" and e.get("timestamp") > 20
        ]
        assert not second_log, (
            "Down after resolution must not re-fire a 'missiled' event; "
            "actor's pending-lock state was not cleared"
        )


# ---------------------------------------------------------------------------
# Section 6 — Legacy literal guard
# ---------------------------------------------------------------------------


def _scan_production_files() -> list[pathlib.Path]:
    """Yield all production .py / .html files under the project package,
    skipping migrations, caches, and this spec file itself.
    """
    root = _project_root()
    out: list[pathlib.Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix not in _SCANNED_EXTENSIONS:
            continue
        if any(part in _GUARD_SKIP_DIRS for part in path.parts):
            continue
        if path.name in _GUARD_EXEMPT_BASENAMES:
            continue
        out.append(path)
    return out


# bug-class: doc/code consistency
def test_legacy_missile_event_type_string_is_absent_from_codebase():
    """Pre-existing-bug surface: no production .py or .html under
    ``laserforce_simulator/`` may contain the literal ``"missile_hit"`` or
    the legacy unsplit ``event_type="missile"`` string after RES-03 lands.

    Both literals were the source of the RES-02 silent chart bug
    (game_analysis.py and the chart-shots / chart-lives / chart-points
    scanners in game_round_events.html compared against an event type that
    never existed). They must be cleaned up.

    Scope is pinned by ``_SCANNED_EXTENSIONS`` at the top of this file.
    """
    offenders_missile_hit: list[str] = []
    offenders_legacy_missile: list[str] = []
    legacy_pattern = re.compile(r"""event_type\s*=\s*['"]missile['"]""")

    for path in _scan_production_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        # The whole word: ``missile_hits`` is a scorecard key in ``fps_sm5``'s
        # match files (IMPORT-13), not the old event type.
        if re.search(r"\bmissile_hit\b", text):
            offenders_missile_hit.append(str(path))
        if legacy_pattern.search(text):
            offenders_legacy_missile.append(str(path))

    assert not offenders_missile_hit, (
        "literal 'missile_hit' (RES-02 pre-existing-bug surface) must be "
        "removed by RES-03; still present in:\n  - "
        + "\n  - ".join(offenders_missile_hit)
    )
    assert not offenders_legacy_missile, (
        "legacy event_type=\"missile\" must be split into 'locking' and "
        "'missiled' by RES-03; still present in:\n  - "
        + "\n  - ".join(offenders_legacy_missile)
    )


# ---------------------------------------------------------------------------
# Section 7 — Domain glossary update
# ---------------------------------------------------------------------------


# bug-class: doc/code consistency
def test_context_md_defines_locking_and_missiled_terms():
    """GLOSSARY.md is the project glossary; RES-03 adds the new domain
    terms. We check both common locations (root and ``docs/GLOSSARY.md``)
    and require the strings ``Locking event``, ``Missiled event``, and
    ``Friendly fire`` to appear at least once in whichever file exists.
    """
    root = _project_root().parent  # repo root (parent of laserforce_simulator/)
    candidates = [root / "GLOSSARY.md", root / "docs" / "GLOSSARY.md"]
    existing = [p for p in candidates if p.exists()]
    assert existing, (
        "neither GLOSSARY.md nor docs/GLOSSARY.md exists — RES-03 glossary "
        "update has nothing to update"
    )
    body = "\n".join(p.read_text(encoding="utf-8") for p in existing)
    for term in ("Locking event", "Missiled event", "Friendly fire"):
        assert term in body, (
            f"GLOSSARY.md must define the RES-03 term {term!r}; substring " f"not found"
        )


# ---------------------------------------------------------------------------
# Section 8 — Determinism
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRes03Determinism:
    """Same seed + same rosters ⇒ identical locking / missiled sequence.
    Mirrors the SIM-07 / SIM-08 contract scoped to RES-03's new event
    types.
    """

    # bug-class: determinism
    def test_same_seed_produces_identical_locking_and_missiled_sequence(self):
        """Two runs of the same seeded round emit byte-identical (event_type,
        timestamp, metadata) tuples for the locking + missiled subset.
        """
        run_a = _missile_subset(_simulate_round_log(seed=42, ticks=1800))
        run_b = _missile_subset(_simulate_round_log(seed=42, ticks=1800))
        assert run_a, "fixture produced no locking/missiled events to compare"
        assert run_a == run_b, (
            "seeded round must produce identical locking/missiled sequence "
            "across runs (SIM-07 contract); divergence detected"
        )


# ===== Missile-log stats surface =====
import unittest

from dataclasses import fields

from matches.missile_log_stats import (
    MissileLogSummary,
    MissileRow,
    summarize_missile_log,
)
from laserforce_simulator.testing import run_project_python


def _ev(
    *,
    timestamp: int = 100,
    result: str = "hit",
    actor_role: str = "commander",
    target_role: str = "heavy",
    friendly_fire: bool = False,
    description: str = "missile hits target",
    points_awarded: int | None = 500,
) -> dict:
    return {
        "timestamp": timestamp,
        "metadata": {
            "result": result,
            "actor_role": actor_role,
            "target_role": target_role,
            "friendly_fire": friendly_fire,
        },
        "description": description,
        "points_awarded": points_awarded,
    }


def _summary(events: list[dict], locks: int | None = None) -> MissileLogSummary:
    """``summarize_missile_log`` with ``locks`` defaulting to one per missile."""
    return summarize_missile_log(events, locks=len(events) if locks is None else locks)


class TestSummarizeMissileLogEmpty(unittest.TestCase):
    def test_empty_input(self) -> None:
        out = summarize_missile_log([], locks=0)
        self.assertEqual(
            out, MissileLogSummary(locks=0, missiles=0, conversion=0.0, rows=[])
        )

    def test_zero_locks_gives_zero_conversion(self) -> None:
        # MECH-21: 0 locks short-circuits the 0/0 conversion cleanly.
        out = summarize_missile_log([], locks=0)
        self.assertEqual(out.conversion, 0.0)


class TestSummarizeMissileLogCounts(unittest.TestCase):
    """MECH-21: every launched missile hits, so the figure is conversion,
    missiles / locks * 100 (spec #583 [9])."""

    def test_four_locks_two_missiles_is_fifty_percent(self) -> None:
        out = summarize_missile_log([_ev(), _ev()], locks=4)
        self.assertEqual(out.locks, 4)
        self.assertEqual(out.missiles, 2)
        self.assertEqual(out.conversion, 50.0)

    def test_locks_with_no_missile_give_zero_conversion(self) -> None:
        out = summarize_missile_log([], locks=3)
        self.assertEqual((out.locks, out.missiles), (3, 0))
        self.assertEqual(out.conversion, 0.0)

    def test_old_keys_are_gone(self) -> None:
        out = summarize_missile_log([_ev()], locks=1)
        self.assertEqual(
            {f.name for f in fields(out)}, {"locks", "missiles", "conversion", "rows"}
        )


class TestFriendlyFireRows(unittest.TestCase):
    def test_friendly_fire_missile_counted(self) -> None:
        # GLOSSARY.md: the missile landed; FF is qualitative, not discount.
        out = _summary([_ev(friendly_fire=True), _ev()])
        self.assertEqual(out.missiles, 2)

    def test_row_class_marks_friendly_fire(self) -> None:
        out = _summary([_ev(result="hit", friendly_fire=True)])
        self.assertIn("friendly-fire", out.rows[0]["row_class"])

    def test_row_class_default_when_not_friendly(self) -> None:
        out = _summary([_ev(result="hit", friendly_fire=False)])
        self.assertEqual(out.rows[0]["row_class"], "missile-row")


class TestMmssFormatting(unittest.TestCase):
    def test_zero_tick(self) -> None:
        out = _summary([_ev(timestamp=0)])
        self.assertEqual(out.rows[0]["timestamp_mmss"], "00:00")

    def test_tick_2_is_one_second(self) -> None:
        # TIME-01: 2 ticks = 1 second.
        out = _summary([_ev(timestamp=2)])
        self.assertEqual(out.rows[0]["timestamp_mmss"], "00:01")

    def test_round_end_tick_1800(self) -> None:
        # 1800 ticks = 900 seconds = 15:00.
        out = _summary([_ev(timestamp=1800)])
        self.assertEqual(out.rows[0]["timestamp_mmss"], "15:00")

    def test_mid_round_tick(self) -> None:
        # 245 ticks // 2 = 122 s = 2:02.
        out = _summary([_ev(timestamp=245)])
        self.assertEqual(out.rows[0]["timestamp_mmss"], "02:02")


class TestRowShape(unittest.TestCase):
    def test_no_event_orm_ref_in_row(self) -> None:
        out = _summary([_ev()])
        self.assertNotIn("event", out.rows[0])

    def test_row_carries_description_and_points_flat(self) -> None:
        out = _summary([_ev(description="missile detonates", points_awarded=500)])
        self.assertEqual(out.rows[0]["description"], "missile detonates")
        self.assertEqual(out.rows[0]["points"], 500)

    def test_null_points_coalesce_to_zero(self) -> None:
        out = _summary([_ev(points_awarded=None)])
        self.assertEqual(out.rows[0]["points"], 0)

    def test_missing_metadata_keys_default_to_empty_str(self) -> None:
        ev = {"timestamp": 10, "metadata": {}, "description": "", "points_awarded": 0}
        out = _summary([ev])
        self.assertEqual(out.rows[0]["actor_role"], "")
        self.assertEqual(out.rows[0]["target_role"], "")
        self.assertEqual(out.rows[0]["result"], "")
        self.assertFalse(out.rows[0]["friendly_fire"])

    def test_missile_row_dataclass_is_frozen(self) -> None:
        row = MissileRow(
            timestamp=0,
            timestamp_mmss="00:00",
            actor_role="",
            target_role="",
            result="",
            friendly_fire=False,
            description="",
            points=0,
            row_class="missile-row",
        )
        with self.assertRaises(Exception):
            row.timestamp = 5  # type: ignore[misc]


class TestNoDjangoImportsLeaked(unittest.TestCase):
    def test_clean_import_in_subprocess(self) -> None:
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
            import matches.missile_log_stats  # noqa: F401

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


if __name__ == "__main__":
    unittest.main()
