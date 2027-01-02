"""``BatchSimulator`` — public simulator class and batch-execution glue.

The class is the sole simulator post-SIM-09; it carries the public surface
every caller depends on (``simulate_match``, ``simulate_single_round_detailed``,
``simulate_scheduled_round``, ``run``, ``run_incremental``, ``save_games``,
``replay_round``). Per-tick mechanics live in ``round_loop`` and ORM
serialisation lives in ``persistence``; both are called from this module.

The module-level ``random`` import is the canonical patch target —
``patch("matches.simulation.random.randint")`` resolves through the
``__init__.py`` re-export to the very ``random`` module the entrypoints
methods use, so tests keep working.
"""

import logging
import random
from typing import Iterator, Optional

from django.db import transaction

from ..models import FIDELITY_RANK, Match, GameRound
from ..sim_helpers.combat import (
    _get_los_targets,
    plan_action,
    attempt_resupply as _attempt_resupply_shared,
    capture_base as _capture_base_shared,
    award_bases as _award_bases_shared,
    cancel_missile_lock,
    resolve_dodge,
    start_missile_lock as _start_missile_lock_shared,
    tick_missile_lock as _tick_missile_lock_shared,
)
from ..sim_helpers.base_run import (
    roll_own_start,
    start_on_nuke_fire,
    tick_base_run,
    tick_draws,
)
from ..sim_helpers.board_flip import crossing, tick_flip
from ..sim_helpers.down import record_down
from ..sim_helpers.downed_option import flee, overrides_stay_hidden, plan_is_live
from ..sim_helpers.hiding import hide_cell, holds_in_place
from ..sim_helpers.sighting import sighting_attempts
from ..sim_helpers.event_log import EventLog
from ..sim_helpers.follow_rule import may_tag, record_step
from ..sim_helpers.map_loader import (
    load_map_context,
    zone_from_cell,
)
from ..sim_helpers import (
    field_of_view,
    knowledge,
    locks,
    nuke_arming,
    nuke_calls,
    pace,
    teammates,
)
from ..sim_helpers.mechanics import cooldown_ticks, same_target_barred
from ..sim_helpers.retag import retag_attempts
from ..sim_helpers.modes import update_mode
from ..sim_helpers.pathfinding import (
    MAX_STEP_PAST,
    astar_advance_cached,
    feet_per_second,
    squares_this_tick,
    choose_goal_cell,
)
from ..sim_helpers.home_arena import HOME_STATS, home_stats
from ..sim_helpers.pending_events import (
    PendingNuke,
    PendingFollowup,
    PendingReaction,
)
from ..sim_helpers.resupply_queue import resolve_resupply_requests
from ..sim_helpers.resupply_visit import end_open_visits
from ..sim_helpers.role_constants import ROLE_STATS
from ..sim_helpers.round_context import RoundContext
from ..sim_helpers.shot import (
    SHOT_KIND_FOLLOW_UP,
    SHOT_KIND_INITIAL,
    SHOT_KIND_OVERWATCH,
    SHOT_KIND_REACTION,
    resolve_early_shot,
    resolve_shot,
)
from ..sim_helpers.spawn_assigner import assign_spawn_cells, spread_shared_cells
from ..sim_helpers.time_constants import TICKS_PER_ROUND

from . import persistence
from .round_run import RoundRun
from .round_loop import (
    _apply_nuke_reaction_flags,
    _apply_score_broadcast,
    _broadcast_communication,
    _update_player_memory,
)

# NOTE: ``_actor_meta`` / ``_target_meta`` / ``_build_meta`` are gone —
# the EventLog candidate moved the RES-02b universal metadata-snapshot
# helpers into ``sim_helpers.event_log`` as private to the EventLog
# class (single source of truth for the GameEvent-dict shape).
#
# NOTE: ``_resupply_event_dict`` and the resupply-side ``_batch_emit`` lambda
# inside ``_simulate_round`` are gone — the EventLog candidate collapsed the
# resupply_queue ↔ simulation callable seam. The resupply verbs
# (``ctx.events.resupply_lives`` / ``.resupply_ammo`` / ``.combo_resupply``)
# now own the wire-shape; helpers take ``ctx`` directly.


# Module logger
logger = logging.getLogger(__name__)


# _elevation_hit_modifier, elevation_hit_modifier, _can_tag_through_windowed_wall,
# _get_los_targets, _get_base_interaction, and _NEUTRAL_BASE_TYPES are imported
# from sim_helpers/combat.py and re-exported via __init__.py for backward
# compatibility.


class _PlayerData:
    """Lightweight picklable stand-in for a Player ORM object.

    Holds pre-computed stat_for_simulation() values so worker processes
    can call _make_players() without touching the Django ORM.
    """

    def __init__(
        self, player_id: int | str, name: str, stats: dict, home_site: str = ""
    ) -> None:
        self.id = player_id
        self.name = name
        self._stats = stats
        self.home_site = home_site

    def stat_for_simulation(self, stat_name: str, role: str) -> int:
        return self._stats[stat_name]


_SIMULATION_STATS = (
    "accuracy",
    "survival",
    "player_awareness",
    "game_awareness",
    "decision_making",
    "stamina",
    "special_usage",
    "resupply_efficiency",
    "resupply_synergy",
    "teamwork",
    "communication",
    "resource_awareness",
    "speed",
    "positioning",
    "flexibility",  # MECH-24: the Dodge chance
    "adaptability",  # CAL-07: part of the Skill rating
)


def _roster_from_snapshot(side_list) -> list:
    """GEN-01: rebuild a ``list[(role, _PlayerData)]`` from a snapshot side.

    Each entry in ``side_list`` is a roster-snapshot dict
    ``{"player_id", "name", "role", "stats": {<16 sim-stats>: int}}``. The
    snapshot already holds the boosted (post-``stat_for_simulation``) values,
    so ``_PlayerData.stat_for_simulation`` returning them verbatim re-bakes
    IDENTICAL ``PlayerState``s — exact reproduction. The 16 ``"stats"`` keys
    are exactly the keys ``_make_players`` reads (``_SIMULATION_STATS``), so
    no ``KeyError``. MOVE-06: a snapshot from before a stat joined
    ``_SIMULATION_STATS`` (``positioning``; MECH-24 ``flexibility``; CAL-07
    ``adaptability``) gets that
    stat's default, 50, so
    an old round still re-simulates (on today's engine, so not identically).
    """
    return [
        (
            entry["role"],
            _PlayerData(
                entry["player_id"],
                entry["name"],
                {s: entry["stats"].get(s, 50) for s in _SIMULATION_STATS},
            ),
        )
        for entry in side_list
    ]


def _precompute_roster(roster) -> list:
    """Convert a roster of (role, Player) tuples into picklable (role, _PlayerData) pairs.

    Pre-computes all stat_for_simulation() values so worker processes never
    touch the Django ORM.
    """
    result = []
    for role, player_model in roster:
        stats = {
            s: player_model.stat_for_simulation(s, role) for s in _SIMULATION_STATS
        }
        home_site = getattr(player_model, "home_site", "")
        result.append(
            (role, _PlayerData(player_model.id, player_model.name, stats, home_site))
        )
    return result


def _chunk_size_for(n: int) -> int:
    """SIM-10: adaptive chunk size — ~50 snapshots per run regardless of n.

    Returns an int in ``[1, 25]`` chosen so a full run of ``n`` games yields
    roughly 50 progress snapshots: ``n // 50`` clamped into ``[1, 25]``. Used
    by :meth:`BatchSimulator.run_incremental` to decide how often to yield a
    partial-aggregate snapshot.
    """
    return max(1, min(25, n // 50))


#: MECH-18: the plans that use the player's tick, so no Re-sighting Shot joins them.
_BUSY_PLANS = frozenset(
    {
        "tag",
        "early_shot",
        "missile",
        "resupply_ammo",
        "resupply_lives",
        "capture_base",
        "use_special",
        "dodge",
    }
)


def _settle_beside_goal(
    player, goal_cell: tuple[int, int], occupied: set[tuple[int, int]]
) -> None:
    """MOVE-05: a player who cannot get closer because someone stands on their Goal
    cell has arrived. The commitment moves to the Cell they are on, so
    ``choose_goal_cell`` treats the goal as reached instead of waiting for it."""
    committed = player._committed_goal
    route = player._path_cache[1] if player._path_cache else []
    if (
        committed is not None
        and committed[0] == goal_cell
        and goal_cell in occupied
        and 0 < len(route) <= 1 + MAX_STEP_PAST
    ):
        player._committed_goal = ((player.cell_row, player.cell_col), *committed[1:])
        player._path_cache = None


class BatchSimulator:
    """Pure in-memory simulator for running N rounds without DB writes.

    Every computation uses PlayerState dataclass objects so there are no
    ORM saves, refreshes, or GameEvent inserts.  One round typically runs
    in ~25 ms instead of ~9 s, making 100-round batches feasible in <3 s.
    """

    ROLE_STARTING_RESOURCES = {
        "commander": {"lives": 15, "shots": 30, "special": 0, "missiles": 5},
        "heavy": {"lives": 10, "shots": 20, "special": 0, "missiles": 5},
        "scout": {"lives": 15, "shots": 30, "special": 0, "missiles": 0},
        "medic": {"lives": 20, "shots": 15, "special": 0, "missiles": 0},
        "ammo": {"lives": 10, "shots": 15, "special": 0, "missiles": 0},
    }

    # 0.5-second tick: models real shot speeds (regular=2/s, heavy=1/s).
    TICK = 0.5

    # SIM-09: round length, patchable in tests (e.g. ``patch.object(
    # BatchSimulator, "ROUND_TICKS", 40)``) so fast-path tests can simulate
    # a short round without monkeypatching the module-level constant.
    ROUND_TICKS = TICKS_PER_ROUND

    # SIM-09: per-side bonus points for eliminating the opposing team
    # within ``TEAM_ELIM_BONUS_CUTOFF_TICKS``. Applied per-Match in
    # ``simulate_match`` (mirrors the former ``ResourceBasedSimulator``
    # elimination bonus).
    elimination_bonus = 10000

    @staticmethod
    def _is_flipped(game_index: int) -> bool:
        """SIM-08: per-game orientation parity — flipped iff the index is odd.

        Single source of truth for the side-alternation rule, shared by
        ``_side_order`` (serial) and ``_run_parallel``. An even game count
        yields an exact 50/50 split; an odd count differs by exactly one
        game. Pure function of the loop index — NEVER consumes the RNG.
        """
        return bool(game_index & 1)

    @staticmethod
    def _side_order(
        game_index: int,
        red_roster: list,
        blue_roster: list,
    ) -> tuple[list, list, bool]:
        """SIM-08: deterministic per-game side assignment.

        Returns ``(side_red_roster, side_blue_roster, flipped)`` for game
        ``game_index``, with ``flipped`` from :meth:`_is_flipped`. When
        ``flipped`` is ``True`` the canonical blue roster is passed as the
        physical "red" side and vice versa, so ``_simulate_round`` sees the
        swapped rosters; callers de-flip results back to team position using
        the returned ``flipped`` flag.
        """
        flipped = BatchSimulator._is_flipped(game_index)
        if flipped:
            return blue_roster, red_roster, True
        return red_roster, blue_roster, False

    @staticmethod
    def _aggregate_batch(games: list[tuple[dict, int, bool]], n: int) -> dict:
        """SIM-08: build the run()/_run_parallel result dict from per-game
        ``(result, seed, flipped)`` triples.

        This is the SINGLE aggregation path shared by the serial and
        parallel runs, so the contractually-required serial==parallel
        guarantee (identical team-position aggregates AND ``side_advantage``
        for a given master_seed) is structurally impossible to break by
        drift between two copies of the logic.

        ``red_*`` / ``blue_*`` are TEAM-POSITION keyed (the team passed as
        the team_red / team_blue argument, de-flipped from the physical side
        it actually played); ``side_advantage`` carries the raw
        physical-side signal (whichever team really played red / blue).
        """
        red_wins = blue_wins = ties = 0
        red_scores: list = []
        blue_scores: list = []
        red_survivors_list: list = []
        blue_survivors_list: list = []
        # Each entry is (team_position_score_diff, seed, flipped).
        round_seeds: list = []
        # Raw PHYSICAL-side accumulators for the side_advantage dict.
        red_side_wins = blue_side_wins = side_ties = 0
        red_side_scores: list = []
        blue_side_scores: list = []

        for result, s, flipped in games:
            phys_rp, phys_bp = result["red_points"], result["blue_points"]
            # De-flip the physical-side result back to team position.
            if flipped:
                rp, bp = phys_bp, phys_rp
                red_surv = result["blue_survivors"]
                blue_surv = result["red_survivors"]
            else:
                rp, bp = phys_rp, phys_bp
                red_surv = result["red_survivors"]
                blue_surv = result["blue_survivors"]

            round_seeds.append((rp - bp, s, flipped))
            if rp > bp:
                red_wins += 1
            elif bp > rp:
                blue_wins += 1
            else:
                ties += 1
            red_scores.append(rp)
            blue_scores.append(bp)
            red_survivors_list.append(red_surv)
            blue_survivors_list.append(blue_surv)

            # Physical-side aggregation (un-de-flipped).
            if phys_rp > phys_bp:
                red_side_wins += 1
            elif phys_bp > phys_rp:
                blue_side_wins += 1
            else:
                side_ties += 1
            red_side_scores.append(phys_rp)
            blue_side_scores.append(phys_bp)

        # Pick the 10 most average and 10 most outlier rounds by score diff.
        if round_seeds:
            mean_diff = sum(d for d, _, _ in round_seeds) / n
            ranked = sorted(round_seeds, key=lambda x: abs(x[0] - mean_diff))
            # JSON-safe [seed, flipped] pairs (lists, not tuples) so they
            # survive a Django session round-trip unchanged.
            avg_seeds = [[s, f] for _, s, f in ranked[:10]]
            outlier_seeds = [[s, f] for _, s, f in ranked[-10:]]
        else:
            avg_seeds = outlier_seeds = []

        avg = lambda lst: sum(lst) / len(lst) if lst else 0
        pct = lambda w: w / n * 100 if n else 0.0
        return {
            "n": n,
            "red_wins": red_wins,
            "blue_wins": blue_wins,
            "ties": ties,
            "red_win_pct": pct(red_wins),
            "blue_win_pct": pct(blue_wins),
            "avg_red_score": avg(red_scores),
            "avg_blue_score": avg(blue_scores),
            "avg_red_survivors": avg(red_survivors_list),
            "avg_blue_survivors": avg(blue_survivors_list),
            "red_scores": red_scores,
            "blue_scores": blue_scores,
            "avg_seeds": avg_seeds,
            "outlier_seeds": outlier_seeds,
            # Every game's [seed, flipped], in the order of red_scores / blue_scores.
            # Seeds are strings: 63 bits do not fit a JavaScript number.
            "game_seeds": [[str(s), f] for _, s, f in round_seeds],
            # Raw map-side advantage signal across the batch.
            "side_advantage": {
                "n": n,
                "red_side_wins": red_side_wins,
                "blue_side_wins": blue_side_wins,
                "side_ties": side_ties,
                "red_side_win_pct": pct(red_side_wins),
                "blue_side_win_pct": pct(blue_side_wins),
                "avg_red_side_score": avg(red_side_scores),
                "avg_blue_side_score": avg(blue_side_scores),
            },
        }

    def run(
        self,
        team_red,
        team_blue,
        n: int = 100,
        *,
        arena_map=None,
        workers: Optional[int] = None,
        master_seed: Optional[int] = None,
    ) -> dict:
        """Simulate n rounds and return aggregate statistics.

        SIM-10: re-implemented as a consumer of :meth:`run_incremental` — the
        generator is the sole game-loop and the sole caller of
        :meth:`_aggregate_batch`. Behaviour and return value are unchanged
        from the caller's perspective.

        Loads team rosters from the DB once upfront, then runs n purely
        in-memory rounds and aggregates the outcomes. Pass arena_map to enable
        cell-aware pathfinding movement; omit for the 3-zone fallback.

        workers: number of parallel worker processes.  None / 1 = serial.
        Values > 1 dispatch rounds to a ProcessPoolExecutor; set to
        os.cpu_count() for full parallelism.

        master_seed: 63-bit integer seeding the per-round seed generator.
        When None, a fresh OS-entropy generator picks one (independent of the
        global RNG). Serial and parallel paths derive identical per-round
        seeds from the same master_seed, so a given master_seed always
        reproduces the same batch of games.
        """
        last = None
        for snap in self.run_incremental(
            team_red,
            team_blue,
            n,
            arena_map=arena_map,
            workers=workers,
            master_seed=master_seed,
        ):
            last = snap
        if last is None:
            # Defensive: run_incremental always yields at least once (even for
            # n == 0 it emits the terminal empty-aggregate snapshot). This
            # branch is unreachable under the current contract.
            return self._aggregate_batch([], 0)
        return last["aggregate"]

    def run_incremental(
        self,
        team_red,
        team_blue,
        n: int = 100,
        *,
        arena_map=None,
        workers: Optional[int] = None,
        master_seed: Optional[int] = None,
    ) -> Iterator[dict]:
        """SIM-10: Generator twin of :meth:`run`. Yields partial-aggregate
        snapshots at chunk boundaries (submission-indexed); the final yielded
        snapshot's ``aggregate`` dict equals what :meth:`run` would return
        for the same args.

        Each snapshot is a dict with exactly three keys:

        - ``completed`` (``int``): number of games included in ``aggregate``;
          monotonic non-decreasing across yields; final yield has
          ``completed == n``.
        - ``total`` (``int``): equal to ``n`` for every yield.
        - ``aggregate`` (``dict``): the existing :meth:`_aggregate_batch`
          output dict over games ``[0..completed)`` (submission-indexed).

        Serial (``workers in (None, 1)``) and parallel (``workers > 1``)
        paths produce **identical snapshots at every chunk boundary** for
        the same ``master_seed``.

        Fail-fast: the first failing per-game ``.result()`` cancels every
        pending future (best-effort) and re-raises the original exception
        out of the generator. In serial mode the exception simply propagates.

        ``n == 0`` yields one terminal snapshot with an empty aggregate and
        returns.
        """
        # Read rosters once — list of (role, Player) tuples
        red_roster = list(team_red.active_roster)
        blue_roster = list(team_blue.active_roster)

        movement_ctx, _ = load_map_context(arena_map)

        if master_seed is None:
            master_seed = random.Random().getrandbits(63)
        gen = random.Random(master_seed)

        # n == 0: one terminal snapshot, empty aggregate.
        if n <= 0:
            yield {
                "completed": 0,
                "total": 0,
                "aggregate": self._aggregate_batch([], 0),
            }
            return

        chunk = _chunk_size_for(n)

        if workers and workers > 1:
            yield from self._run_incremental_parallel(
                red_roster, blue_roster, n, movement_ctx, workers, gen, chunk
            )
            return

        # Serial path — submission-indexed snapshots at every chunk boundary.
        games: list[tuple[dict, int, bool]] = []
        for i in range(n):
            s = gen.getrandbits(63)
            side_red, side_blue, flipped = self._side_order(i, red_roster, blue_roster)
            random.seed(s)
            result, _, _ = self._simulate_round(
                side_red, side_blue, movement_ctx=movement_ctx
            )
            games.append((result, s, flipped))

            completed = i + 1
            # Emit on every multiple of chunk; the final boundary (completed
            # == n) is always emitted because it is either a multiple of
            # chunk or hits the explicit final-emission branch below.
            if completed % chunk == 0 or completed == n:
                yield {
                    "completed": completed,
                    "total": n,
                    "aggregate": self._aggregate_batch(games[:completed], completed),
                }

    def _run_incremental_parallel(
        self,
        red_roster,
        blue_roster,
        n: int,
        movement_ctx,
        workers: int,
        gen: random.Random,
        chunk: int,
    ) -> Iterator[dict]:
        """SIM-10: parallel branch of :meth:`run_incremental`.

        Submits all ``n`` games up front to a ``ProcessPoolExecutor``,
        drains via ``as_completed`` for liveness, but **gates** snapshot
        emission on a ``pending_boundary`` watermark so snapshots are
        emitted in strict submission-index order — identical to the
        serial path at every chunk boundary for a given ``master_seed``.

        Fail-fast: the first ``.result()`` exception cancels every still
        pending future (best-effort) and re-raises out of the generator;
        the ``ProcessPoolExecutor`` context manager handles pool shutdown.
        """
        from concurrent.futures import ProcessPoolExecutor, as_completed
        from matches.sim_helpers.parallel_worker import (
            batch_round_worker,
            worker_django_init,
        )

        red_data = _precompute_roster(red_roster)
        blue_data = _precompute_roster(blue_roster)

        # Generate n distinct integer seeds and orientations in the parent
        # — identical to the serial path so a given master_seed produces
        # the same per-game (seed, flipped) pairs in both modes.
        seeds = [gen.getrandbits(63) for _ in range(n)]
        flips = [self._is_flipped(i) for i in range(n)]

        # Pre-allocated per-game results in submission order.
        games_results: list[Optional[tuple[dict, int, bool]]] = [None] * n

        with ProcessPoolExecutor(
            max_workers=workers, initializer=worker_django_init
        ) as executor:
            future_to_index: dict = {}
            for i in range(n):
                future = executor.submit(
                    batch_round_worker,
                    (red_data, blue_data, movement_ctx, seeds[i], flips[i]),
                )
                future_to_index[future] = i

            pending_boundary = chunk  # Next boundary awaiting emission.

            try:
                for future in as_completed(future_to_index):
                    idx = future_to_index[future]
                    try:
                        result = future.result()
                    except BaseException:
                        # Fail-fast: cancel every future (a no-op on the
                        # one that just raised and on any already-completed
                        # ones; effective on still-pending submissions).
                        for f in future_to_index:
                            f.cancel()
                        raise
                    games_results[idx] = (result, seeds[idx], flips[idx])

                    # Emit every now-ready boundary in order. A single
                    # as_completed step can bridge multiple boundaries
                    # (a long gap of contiguous slots fills at once), so
                    # loop until the next boundary is not yet ready.
                    while pending_boundary <= n and all(
                        games_results[j] is not None for j in range(pending_boundary)
                    ):
                        completed = pending_boundary
                        # All slots [0..completed) are populated by the
                        # all(...) gate above; the cast strips the Optional.
                        completed_games = [
                            g for g in games_results[:completed] if g is not None
                        ]
                        yield {
                            "completed": completed,
                            "total": n,
                            "aggregate": self._aggregate_batch(
                                completed_games, completed
                            ),
                        }
                        # Step the watermark; the final boundary is n even
                        # when n is not a multiple of chunk.
                        if pending_boundary == n:
                            pending_boundary = n + 1
                            break
                        next_boundary = pending_boundary + chunk
                        pending_boundary = min(next_boundary, n)
            finally:
                # Context-manager __exit__ shuts down the pool; nothing
                # else to do here. (Kept as an explicit anchor for the
                # fail-fast comment above.)
                pass

    # ------------------------------------------------------------------ #
    # SIM-09: view-path persistence (replaces ResourceBasedSimulator)
    # ------------------------------------------------------------------ #

    def _simulate_and_flush_round(
        self,
        team_red,
        team_blue,
        *,
        match,
        round_number: int,
        movement_ctx,
        arena_map,
        zone_size: int | None,
        fidelity: str = "scores",
        rng_seed: int | None = None,
    ) -> "GameRound":
        """Draw a fresh 63-bit seed (or take ``rng_seed``), ``random.seed()`` it, simulate one round
        in-memory via ``_simulate_round``, and persist it through
        ``_flush_to_db``.

        SIM-09 helper shared by :meth:`simulate_match` (called twice —
        round 1 with canonical args, round 2 with reversed args for the
        per-Match colour swap) and :meth:`simulate_single_round_detailed`.
        Each call draws its own independent seed, mirroring the per-round
        seed-draw in :meth:`run`. The colour swap is a property of how
        ``simulate_match`` *calls* this helper (which team it passes as
        ``team_red``), not of the helper itself — the helper always sees
        canonical "team_red plays red" inputs.
        """
        red_roster = list(team_red.active_roster)
        blue_roster = list(team_blue.active_roster)

        # RV-07 retro: a caller may pin the seed (seed_browser_check's review Round);
        # otherwise each Round draws its own, independent of the global stream.
        seed = rng_seed if rng_seed is not None else random.Random().getrandbits(63)
        random.seed(seed)

        # GEN-01: the scores tier collects NO event buffer (the tick loop
        # still runs in full; only persistence differs). At combat/full a
        # real list is collected so the combat/movement/highlights blocks
        # have rows to write. _simulate_round(event_log=None) builds the
        # null-object EventLog(persist=False), so scores allocates nothing.
        events: list | None
        if FIDELITY_RANK[fidelity] >= FIDELITY_RANK["combat"]:
            events = []
        else:
            events = None
        result, red_players, blue_players = self._simulate_round(
            red_roster,
            blue_roster,
            event_log=events,
            movement_ctx=movement_ctx,
        )
        return self._flush_to_db(
            team_red,
            team_blue,
            result,
            red_players,
            blue_players,
            events,
            rng_seed=seed,
            movement_ctx=movement_ctx,
            match=match,
            round_number=round_number,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
        )

    @transaction.atomic
    def simulate_match(
        self,
        team_red,
        team_blue,
        match_type: str = "friendly",
        *,
        arena_map=None,
        before_round_hook=None,
        fidelity: str = "scores",
    ) -> Match:
        """Create a ``Match``, simulate its two rounds in-memory, and
        persist everything to the DB.

        SIM-09: replaces ``ResourceBasedSimulator.simulate_match``. The
        per-Match colour swap (round 2 with the team that was blue in
        round 1 playing red) is implemented here by *passing the rosters
        reversed* into the second :meth:`_simulate_and_flush_round`
        call — the stored ``GameRound.team_red`` in round 2 is literally
        the team that physically played red, and the swap is reflected
        when copying per-round point/elimination columns onto the Match.
        This per-Match swap is **distinct** from the SIM-08 batch
        Orientation alternation: there is no ``flipped`` flag, no
        odd/even index parity — every Match's round 2 reverses the
        rosters relative to round 1.

        Atomicity: one outer ``@transaction.atomic`` wraps the Match row
        creation, both round persistences (nested ``_flush_to_db``
        atomics become savepoints under Django's default behaviour), and
        the bonus / completion update. A mid-simulation failure rolls
        back the whole match so no half-built / 0-0 Match is left in the
        DB.
        """
        movement_ctx, zone_size = load_map_context(arena_map)

        match = Match.objects.create(
            team_red=team_red, team_blue=team_blue, match_type=match_type
        )

        # LG-02x-1 — per-Round role re-draw hook (Random-Draw tournaments).
        # When None (every existing caller), no hook fires — byte-unchanged.
        if before_round_hook is not None:
            before_round_hook(1, team_red, team_blue)

        # Round 1: canonical sides (team_red plays red, team_blue plays blue).
        round1 = self._simulate_and_flush_round(
            team_red,
            team_blue,
            match=match,
            round_number=1,
            movement_ctx=movement_ctx,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
        )
        match.red_round1_points = round1.red_points
        match.blue_round1_points = round1.blue_points
        match.red_round1_eliminated = round1.red_team_eliminated
        match.blue_round1_eliminated = round1.blue_team_eliminated
        match.round1_eliminated_at = round1.eliminated_at

        # LG-02x-1 — re-draw roles for round 2 (independent of round 1). Pass
        # the same argument order round 2 uses (team_blue, team_red) so the hook
        # sees the physical red/blue Teams for this round.
        if before_round_hook is not None:
            before_round_hook(2, team_blue, team_red)

        # Round 2: per-Match colour swap — the team that was team_blue in
        # round 1 is passed as team_red here, so the stored sides reflect
        # what physically played which colour this round.
        round2 = self._simulate_and_flush_round(
            team_blue,
            team_red,
            match=match,
            round_number=2,
            movement_ctx=movement_ctx,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
        )
        # round2.red_points is the score of the team that played red this
        # round (= the canonical team_blue argument), so swap when copying
        # onto the team-position-keyed Match columns.
        match.red_round2_points = round2.blue_points
        match.blue_round2_points = round2.red_points
        match.red_round2_eliminated = round2.blue_team_eliminated
        match.blue_round2_eliminated = round2.red_team_eliminated
        match.round2_eliminated_at = round2.eliminated_at

        # Per-side elimination bonus: a side whose opponent was eliminated
        # in a round earns ``elimination_bonus`` for that round.
        if match.red_round1_eliminated:
            match.blue_bonus_points += self.elimination_bonus
        if match.blue_round1_eliminated:
            match.red_bonus_points += self.elimination_bonus
        if match.red_round2_eliminated:
            match.blue_bonus_points += self.elimination_bonus
        if match.blue_round2_eliminated:
            match.red_bonus_points += self.elimination_bonus

        match.is_completed = True
        match.save()

        return match

    @transaction.atomic
    def simulate_single_round_detailed(
        self,
        team_red,
        team_blue,
        *,
        arena_map=None,
        fidelity: str = "scores",
        rng_seed: int | None = None,
    ) -> "GameRound":
        """Simulate a single standalone round (no parent Match) and
        persist it to the DB.

        SIM-09: replaces ``ResourceBasedSimulator.simulate_single_round_detailed``.
        Draws a fresh 63-bit seed, runs one ``_simulate_round``, and
        flushes through ``_flush_to_db`` with ``match=None``.
        """
        movement_ctx, zone_size = load_map_context(arena_map)
        return self._simulate_and_flush_round(
            team_red,
            team_blue,
            match=None,
            round_number=1,
            movement_ctx=movement_ctx,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
            rng_seed=rng_seed,
        )

    # ------------------------------------------------------------------ #
    # GEN-01 — lazy persistence-fidelity upgrade
    # ------------------------------------------------------------------ #

    @transaction.atomic
    def ensure_fidelity(self, game_round, target_fidelity: str) -> "GameRound":
        """Backfill the higher-tier rows onto an existing ``GameRound``.

        GEN-01: re-simulates from ``(rng_seed + roster_snapshot_json +
        arena_map)`` — reading the STORED snapshot, NOT the live
        ``Team.active_roster`` — so the re-sim is exact regardless of LG-04
        development or any later roster edit, then backfills the missing
        higher-tier rows and bumps ``fidelity``. **Never** rewrites the
        scoreboard (``GameRound`` scalar columns / ``PlayerRoundState``):
        re-sim off the same seed + snapshot + map reproduces them exactly,
        so re-writing them is forbidden, not just unnecessary. Idempotent.

        No-op (returns ``game_round`` unchanged) iff the round already meets
        the target tier, OR the snapshot is ``None`` (the defensive guard —
        a ``fidelity < full`` row with a null snapshot is impossible in
        practice, but never crash; render scores-only by returning as-is).
        """
        if (
            FIDELITY_RANK[game_round.fidelity] >= FIDELITY_RANK[target_fidelity]
            or game_round.roster_snapshot_json is None
        ):
            return game_round

        # Rebuild the _PlayerData rosters from the stored snapshot. Each side
        # is a list[(role, _PlayerData)] — the shape _make_players reads.
        snapshot = game_round.roster_snapshot_json
        red_data = _roster_from_snapshot(snapshot["red"])
        blue_data = _roster_from_snapshot(snapshot["blue"])

        # Map context from the round's arena_map (None ⇒ 3-zone fallback,
        # matching every other path). zone_size is unused on the backfill.
        movement_ctx, _ = load_map_context(game_round.arena_map)

        # Re-seed from the stored seed and re-run with full buffer collection
        # (we are upgrading TO at least combat/full). ``_simulate_round``
        # populates the passed ``event_log`` list IN PLACE, so hold a named
        # reference to read the collected events back below.
        events: list = []
        random.seed(game_round.rng_seed)
        # The re-sim result is identical to the stored scoreboard (same seed
        # + snapshot + map), so it is intentionally discarded — ensure_fidelity
        # never rewrites the scoreboard, only backfills the higher-tier rows.
        _result, red_players, blue_players = self._simulate_round(
            red_data, blue_data, event_log=events, movement_ctx=movement_ctx
        )

        # GEN-01: build players_by_id with a tiny read-only query (NOT
        # _write_player_states — that would duplicate the scoreboard rows).
        players_by_id = persistence._players_by_id(red_players, blue_players)

        rank = FIDELITY_RANK[target_fidelity]
        if rank >= FIDELITY_RANK["combat"]:
            persistence._write_combat_events(game_round, events, players_by_id)
            persistence._write_highlights(game_round, events, red_players, blue_players)
        if rank >= FIDELITY_RANK["full"]:
            persistence._write_movement_events(
                game_round,
                red_players,
                blue_players,
                movement_ctx,
                players_by_id,
            )
            persistence._write_cell_occupancy(
                game_round, red_players, blue_players, movement_ctx
            )
            persistence._write_headings(
                game_round, red_players, blue_players, movement_ctx
            )

        game_round.fidelity = target_fidelity
        game_round.save(update_fields=["fidelity"])
        return game_round

    # ------------------------------------------------------------------ #
    # LG-01 — Season-scheduled round simulation
    # ------------------------------------------------------------------ #

    @transaction.atomic
    def simulate_scheduled_round(
        self,
        season,
        team_a,
        team_b,
        round_number: int,
        *,
        arena_map=None,
        season_phase=None,
        leg: int = 1,
        conference=None,
        fidelity: str = "scores",
    ) -> "GameRound":
        """Simulate one Round of a Season Match.

        LG-01 pure orchestration over the existing per-Round
        simulator. The two-Round Match progresses one Round at a
        time:

        * Round 1: find-or-create the Match (Side-agnostic lookup)
          and persist ``GameRound(round_number=1)``. ``Match`` stays
          ``is_completed=False`` so ``calculate_winner`` does not
          fire yet.
        * Round 2: find the existing Match Side-agnostically;
          simulate with **args reversed** (``team_red=team_b,
          team_blue=team_a`` — mirrors ``simulate_match``'s per-Match
          colour swap byte-for-byte); persist
          ``GameRound(round_number=2)``; set ``match.is_completed=True``
          and save so the ``save`` override triggers
          ``calculate_winner``.

        After persistence (either round), call
        ``season.complete_if_finished()`` so the Season auto-
        transitions to ``completed`` when the final fixture lands.

        Raises:
            ValueError: if ``season.state != "active"``.
            ValueError: if ``round_number not in (1, 2)``.
            ValueError: if ``round_number == 2`` and no existing
                Match found for these teams in this Season.
        """
        if season.state != "active":
            raise ValueError(
                f"Season must be active to simulate; got state={season.state!r}"
            )
        if round_number not in (1, 2):
            raise ValueError(f"round_number must be 1 or 2; got {round_number!r}")

        # LG-02-Part2c-2: the implicit-fallback SeasonPhase (phase-less /
        # legacy Season) is an UNSAVED instance (pk is None) and cannot be
        # used in an ORM ``filter()``. Coerce it to None so the find-or-create
        # key is (season, NULL, frozenset(teams)) — byte-identical to the
        # pre-Part2c-2 single-phase behaviour.
        if season_phase is not None and season_phase.pk is None:
            season_phase = None

        # CONF-01: defensively coerce an unpersisted Conference to None (the
        # find-or-create key is UNCHANGED — conference is stamped on the
        # Round-1 create only). Conferences are always persisted at this point.
        if conference is not None and conference.pk is None:
            conference = None

        movement_ctx, zone_size = load_map_context(arena_map)

        # Side-agnostic Match lookup (the team that played red in one
        # round may play blue in the other — the per-Match colour
        # swap is applied at round 2). Two ORM queries, first match
        # wins.
        # LG-02-Part2c-3a: the find-or-create key gains ``leg`` so the two legs
        # of a double_round_robin pairing become DISTINCT Matches. leg=1
        # (default) collapses to the pre-Part2c-3a key plus a constant.
        match = (
            Match.objects.filter(season=season, season_phase=season_phase, leg=leg)
            .filter(team_red=team_a, team_blue=team_b)
            .first()
        ) or (
            Match.objects.filter(season=season, season_phase=season_phase, leg=leg)
            .filter(team_red=team_b, team_blue=team_a)
            .first()
        )

        # =============== Round 1 ===============
        if round_number == 1:
            if match is None:
                match = Match.objects.create(
                    season=season,
                    season_phase=season_phase,
                    leg=leg,
                    # CONF-01: stamp the discriminator on the Round-1 create
                    # only (Round 2 finds the existing Match, never re-stamps).
                    conference=conference,
                    team_red=team_a,
                    team_blue=team_b,
                    is_completed=False,
                )

            game_round = self._simulate_and_flush_round(
                team_a,
                team_b,
                match=match,
                round_number=1,
                movement_ctx=movement_ctx,
                arena_map=arena_map,
                zone_size=zone_size,
                fidelity=fidelity,
            )

            self._persist_round_results(
                match, game_round, round_number=1, swapped=False
            )
            match.save()  # is_completed stays False; no calculate_winner yet
            season.activate_pending_tournament_phase()
            season.complete_if_finished()
            return game_round

        # =============== Round 2 ===============
        if match is None:
            raise ValueError(
                "No round 1 Match found for season="
                f"{getattr(season, 'id', None)!r} team_a={team_a!r} "
                f"team_b={team_b!r}; play round 1 first"
            )

        # Per-Match colour swap: pass the rosters reversed so the
        # stored GameRound reflects which team physically played red
        # this round.
        game_round = self._simulate_and_flush_round(
            team_b,
            team_a,
            match=match,
            round_number=2,
            movement_ctx=movement_ctx,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
        )

        self._persist_round_results(match, game_round, round_number=2, swapped=True)
        match.is_completed = True
        match.save()  # triggers calculate_winner via the save override
        season.activate_pending_tournament_phase()
        season.complete_if_finished()
        return game_round

    def _persist_round_results(
        self,
        match: "Match",
        game_round: "GameRound",
        *,
        round_number: int,
        swapped: bool,
    ) -> None:
        """Map one Round's outcome onto the Match's team-position-keyed columns.

        ``round_number`` selects which `*_roundN_*` columns to write.
        ``swapped`` is ``True`` iff the simulator was invoked with the
        team args reversed (the per-Match colour swap of round 2): when
        swapped, the GameRound's physical red side is team_b (the
        Match's `team_blue`), so red↔blue columns and elimination flags
        are crossed when written back to the Match. This is the single
        source of truth for the round-1/round-2 mapping.
        """
        if swapped:
            red_points = game_round.blue_points
            blue_points = game_round.red_points
            red_eliminated = game_round.blue_team_eliminated
            blue_eliminated = game_round.red_team_eliminated
        else:
            red_points = game_round.red_points
            blue_points = game_round.blue_points
            red_eliminated = game_round.red_team_eliminated
            blue_eliminated = game_round.blue_team_eliminated

        if round_number == 1:
            match.red_round1_points = red_points
            match.blue_round1_points = blue_points
            match.red_round1_eliminated = red_eliminated
            match.blue_round1_eliminated = blue_eliminated
            match.round1_eliminated_at = game_round.eliminated_at
        else:
            match.red_round2_points = red_points
            match.blue_round2_points = blue_points
            match.red_round2_eliminated = red_eliminated
            match.blue_round2_eliminated = blue_eliminated
            match.round2_eliminated_at = game_round.eliminated_at

        # Elimination bonus is symmetric: a team being eliminated this
        # round awards the bonus to its opponent's side of the Match.
        if red_eliminated:
            match.blue_bonus_points += self.elimination_bonus
        if blue_eliminated:
            match.red_bonus_points += self.elimination_bonus

    # ------------------------------------------------------------------ #
    # Internal round simulation
    # ------------------------------------------------------------------ #

    def _make_players(
        self,
        roster,
        team_color: str,
        spawn_cells: dict[str, tuple[int, int]] | None = None,
        zone_data: list[list[int]] | None = None,
        team_spawn_pools: dict | None = None,
        site: str = "",
    ):
        from ..sim_helpers.player_state import PlayerState

        default_zone = 0 if team_color == "red" else 2
        base_spawn = spawn_cells.get(team_color) if spawn_cells else None

        # Pre-compute role-priority spawn assignments for the whole team (MAP-08).
        roster_list = list(roster)
        if team_spawn_pools and spawn_cells and zone_data is not None:
            roster_roles = [role for role, _ in roster_list]
            cell_assignments = assign_spawn_cells(
                roster_roles, team_color, spawn_cells, team_spawn_pools
            )
        else:
            cell_assignments = {}

        scout_index = 0
        players = []
        for idx, (role, player_model) in enumerate(roster_list):
            resources = self.ROLE_STARTING_RESOURCES[role]
            if role == "scout":
                scout_index += 1
                tag_id = f"{team_color}_scout_{scout_index}"
            else:
                tag_id = f"{team_color}_{role}"

            # Determine starting cell using pre-computed assignments (MAP-08).
            if cell_assignments:
                chosen = cell_assignments.get(idx)
                if chosen is not None:
                    cell_row: int | None = chosen[0]
                    cell_col: int | None = chosen[1]
                else:
                    cell_row = None
                    cell_col = None
            elif base_spawn is not None and zone_data is not None:
                cell_row = base_spawn[0]
                cell_col = base_spawn[1]
            else:
                cell_row = None
                cell_col = None

            if cell_row is not None and spawn_cells:
                starting_zone = zone_from_cell(cell_row, cell_col, spawn_cells)
            else:
                starting_zone = default_zone

            state = PlayerState(
                tag_id=tag_id,
                player_id=player_model.id,
                name=player_model.name,
                team_color=team_color,
                role=role,
                accuracy=player_model.stat_for_simulation("accuracy", role),
                survival=player_model.stat_for_simulation("survival", role),
                player_awareness=player_model.stat_for_simulation(
                    "player_awareness", role
                ),
                game_awareness=player_model.stat_for_simulation("game_awareness", role),
                decision_making=player_model.stat_for_simulation(
                    "decision_making", role
                ),
                stamina=player_model.stat_for_simulation("stamina", role),
                special_usage=player_model.stat_for_simulation("special_usage", role),
                resupply_efficiency=player_model.stat_for_simulation(
                    "resupply_efficiency", role
                ),
                resupply_synergy=player_model.stat_for_simulation(
                    "resupply_synergy", role
                ),
                teamwork=player_model.stat_for_simulation("teamwork", role),
                communication=player_model.stat_for_simulation("communication", role),
                resource_awareness=player_model.stat_for_simulation(
                    "resource_awareness", role
                ),
                speed=player_model.stat_for_simulation("speed", role),
                positioning=player_model.stat_for_simulation("positioning", role),
                flexibility=player_model.stat_for_simulation("flexibility", role),
                adaptability=player_model.stat_for_simulation("adaptability", role),
                starting_lives=resources["lives"],
                starting_shots=resources["shots"],
                final_lives=resources["lives"],
                final_shots=resources["shots"],
                final_special=resources["special"],
                final_missiles=resources["missiles"],
                shields=ROLE_STATS[role]["shield"],
                current_zone=starting_zone,
                cell_row=cell_row,
                cell_col=cell_col,
            )
            # CAL-18. A saved Round's roster carries no home site: its stats already
            # include the bonus.
            baked = {s: getattr(state, s) for s in HOME_STATS}
            home_site = getattr(player_model, "home_site", "")
            for stat, value in home_stats(baked, home_site, site).items():
                setattr(state, stat, value)
            players.append(state)
        return players

    def _simulate_round(
        self, red_roster, blue_roster, event_log=None, movement_ctx=None
    ):
        """Returns (result_dict, red_players, blue_players).

        When event_log is a list it is populated with event dicts suitable for
        _flush_to_db, enabling exact replay and DB persistence.
        """
        run = self._begin_round(red_roster, blue_roster, event_log, movement_ctx)
        # TIME-01: fully tick-native loop. `tick` is the integer tick index in
        # [0, self.ROUND_TICKS). All internal comparisons, scheduling, uptime
        # accumulation, and timestamps are in ticks. shot_cooldown() still
        # returns seconds, so it is converted to ticks at each scheduling site.
        # SIM-09: round length is read from ``self.ROUND_TICKS`` (defaults to
        # ``TICKS_PER_ROUND``) so tests can patch it for fast-path runs.
        for tick in range(self.ROUND_TICKS):
            if self._step_round(run, tick):
                break
        return self._finish_round(run)

    def _begin_round(
        self, red_roster, blue_roster, event_log=None, movement_ctx=None
    ) -> RoundRun:
        """LIVE-01: place both teams and build the state ``_step_round`` advances."""
        spawn_cells = movement_ctx["spawn_cells"] if movement_ctx else None
        zone_data = movement_ctx["zone_data"] if movement_ctx else None
        team_spawn_pools = (
            movement_ctx.get("team_spawn_pools") if movement_ctx else None
        )
        site = movement_ctx.site if movement_ctx else ""
        red_players = self._make_players(
            red_roster,
            "red",
            site=site,
            spawn_cells=spawn_cells,
            zone_data=zone_data,
            team_spawn_pools=team_spawn_pools,
        )
        blue_players = self._make_players(
            blue_roster,
            "blue",
            site=site,
            spawn_cells=spawn_cells,
            zone_data=zone_data,
            team_spawn_pools=team_spawn_pools,
        )

        pending_nukes: list[PendingNuke] = []
        pending_followups: list[PendingFollowup] = []
        pending_reactions: list[PendingReaction] = []

        # MOVE-07: one fixed route-noise seed per player for the round, drawn
        # in roster order (red then blue) so serial == parallel. Map rounds only.
        if movement_ctx is not None:
            for p in red_players + blue_players:
                p.route_seed = random.getrandbits(32)

        # RoundContext: the per-round mutable-state bundle threaded through
        # record_down and resolve_shot. Built once here; the all_alive list
        # is rebound at each tick once it is recomputed. Replaces the RV-02
        # static→instance self-stash (``self._event_log`` /
        # ``self._pending_nukes``) that record_down used to reach via
        # ``getattr(self, ...)``; that hack is structurally unnecessary now
        # that ctx carries the references.
        # EventLog wraps the caller-provided ``event_log`` list so the
        # 18 inline ``event_log.append({...})`` sites in this module
        # keep working until step 8 retires them; until then,
        # ``event_log`` (local list) and ``ctx.events.entries`` are
        # the same list. On the batch path (``event_log is None``)
        # the EventLog is the null-object variant (persist=False).
        if event_log is None:
            events_log = EventLog(persist=False)
        else:
            events_log = EventLog(persist=True, buffer=event_log)
        ctx = RoundContext(
            events=events_log,
            pending_nukes=pending_nukes,
            pending_followups=pending_followups,
            pending_reactions=pending_reactions,
            all_alive=[],
            movement_ctx=movement_ctx,
        )

        # MOVE-05: nobody starts on another player's Cell; then MECH-15's opening
        # events record where everyone starts. Neither draws RNG.
        if movement_ctx is not None:
            spread_shared_cells(red_players + blue_players, movement_ctx["adj"])
        for p in red_players + blue_players:
            ctx.events.game_start(p)

        return RoundRun(
            red_players=red_players,
            blue_players=blue_players,
            pending_nukes=pending_nukes,
            ctx=ctx,
            event_log=event_log,
        )

    def _step_round(self, run: RoundRun, tick: int) -> bool:
        """LIVE-01: play one tick of *run*. True when a team is out: the round is over."""
        red_players, blue_players = run.red_players, run.blue_players
        ctx, movement_ctx, event_log = run.ctx, run.ctx.movement_ctx, run.event_log
        pending_nukes = run.pending_nukes
        pending_followups = ctx.pending_followups
        pending_reactions = ctx.pending_reactions
        # TIME-01: `second` is bound to the integer tick so every internal
        # comparison, scheduled time, uptime accumulation, and emitted
        # timestamp below is tick-valued (the canonical unit). The name is
        # retained only to avoid a 50-site mechanical rename in this
        # SIM-09-doomed engine; no value here is in real seconds.
        second = tick
        # --- advance the Locks (MECH-21): sight, launch ---
        self._advance_missile_locks(second, ctx)

        # --- process pending reactions (deferred by shot cooldown) ---
        # Shot-resolver consolidation: each queued reaction dispatches to
        # ``resolve_shot`` with ``kind=SHOT_KIND_REACTION``. The resolver
        # owns the validity gates, hit roll, mutations, Down cascade,
        # events, and reaction-never-re-reacts policy.
        # CAL-02a bug A (2026-11-08): ``ctx.pending_reactions`` is this very
        # list and the resolver appends to it, so it is filtered in place.
        # Rebinding the name left every queued Reaction in an orphan list
        # that never drained.
        due_rx = [rx for rx in pending_reactions if rx.fire_at <= second]
        pending_reactions[:] = [rx for rx in pending_reactions if rx.fire_at > second]
        for rx in due_rx:
            resolve_shot(
                rx.attacker,
                rx.defender,
                second,
                kind=SHOT_KIND_REACTION,
                ctx=ctx,
            )

        # --- process pending follow-ups (deferred by shot cooldown) ---
        # Each queued follow-up dispatches to ``resolve_shot`` with
        # ``kind=SHOT_KIND_FOLLOW_UP`` and the carried ``chain_depth``.
        # The resolver applies the chain cap (``_MAX_CHAIN_DEPTH``) and
        # the no-victim-reaction policy.
        # CAL-02a bug A (2026-11-08): filtered in place, as the Reactions
        # above; ``ctx.pending_followups`` is this list.
        due_fu = [fu for fu in pending_followups if fu.fire_at <= second]
        pending_followups[:] = [fu for fu in pending_followups if fu.fire_at > second]
        for fu in due_fu:
            resolve_shot(
                fu.attacker,
                fu.defender,
                second,
                kind=SHOT_KIND_FOLLOW_UP,
                ctx=ctx,
                chain_depth=fu.chain_depth,
            )

        # --- process pending nukes (MECH-05: after reactions/followups so tag-cancels land first) ---
        fired_n = [n for n in pending_nukes if n.complete_time <= second]
        pending_nukes = [n for n in pending_nukes if n.complete_time > second]
        run.pending_nukes = pending_nukes
        for n in fired_n:
            # MECH-05: check both liveness AND that the fuse was not disarmed via tag-cancel
            nuke_armed = n.player.special_active_until >= n.complete_time
            if n.player.final_lives > 0 and nuke_armed:
                opposing = blue_players if n.player.team_color == "red" else red_players
                self._complete_nuke(n.player, n.complete_time, opposing, ctx)
            elif not n.cancel_logged:
                # RV-02: defensive fallback — a nuke that fizzles without
                # ever passing through record_down (no down/disarm site
                # logged it) still gets exactly one nuke_cancelled record.
                # Normally the down-tick emit already set cancel_logged.
                # LFS-01a: count it, as record_down does. In practice this
                # is the only site that sees a live round's cancels:
                # ``pending_nukes`` is rebound above every tick, so
                # ``ctx.pending_nukes`` (read by record_down) stays the
                # empty list the round started with.
                n.cancel_logged = True
                n.player.counters.own_specials_cancelled += 1
                ctx.events.nuke_cancelled(n.player, int(n.complete_time))

        # --- alive players this tick ---
        red_alive = [
            p for p in red_players if p.final_lives > 0 and p.was_eliminated_at > second
        ]
        blue_alive = [
            p
            for p in blue_players
            if p.final_lives > 0 and p.was_eliminated_at > second
        ]
        all_alive = red_alive + blue_alive
        ctx.all_alive = all_alive

        # MECH-04: mark players reacting to incoming nukes.
        # Runs after drain_nukes so flags apply to still-pending (future) nukes only;
        # a nuke that detonated this tick has already done its damage.
        nuke_calls.spread(pending_nukes, all_alive, second, movement_ctx)  # SM5-07
        _apply_nuke_reaction_flags(all_alive, pending_nukes)

        # MECH-06: per-tick LOS-based memory update + communication broadcast
        if movement_ctx is not None:
            sight_data = movement_ctx.sight_data or {}
            for actor in all_alive:
                if actor.cell_row is None or pace.misses_sightings(actor, second):
                    continue
                actor_key = f"{actor.cell_row},{actor.cell_col}"
                visible_cells = sight_data.get(actor_key, frozenset())
                # Build list of players visible to this actor
                in_sight = [
                    p
                    for p in all_alive
                    if p is not actor
                    and p.cell_row is not None
                    and f"{p.cell_row},{p.cell_col}" in visible_cells
                ]
                seen = field_of_view.spot(actor, in_sight, movement_ctx)  # MECH-27
                knowledge.forget_empty(actor, in_sight, visible_cells)  # MECH-13
                if seen and _update_player_memory(actor, seen, second):
                    _broadcast_communication(actor, all_alive, movement_ctx, second)
            for actor in all_alive:
                teammates.call_status(actor, all_alive, movement_ctx, second)

        # MECH-06: score broadcast every 180 s
        _apply_score_broadcast(all_alive, second)

        random.shuffle(all_alive)

        # MECH-07: Mode switching, map rounds only. Its one roll runs in the
        # shuffled order, so the seed fixes it.
        if movement_ctx is not None:
            for player in all_alive:
                update_mode(player, second)

        # MOVE-01: snapshot each player's previous-tick action BEFORE
        # planning overwrites last_chosen_action, so the always-on Advance
        # can feed choose_goal_cell the same MAP-05 ``intended_action``
        # (prev action) the old in-plan change_zone branch used.
        prev_actions = {
            id(player): getattr(player, "last_chosen_action", "")
            for player in all_alive
        }

        # MECH-24: the lockers of every live Lock on each player, in
        # ``ctx.missile_locks`` insertion order (no RNG). Planning starts no
        # Lock and ends none, so one snapshot before planning holds for all.
        lockers_on: dict[int, list] = {}
        for lock in ctx.missile_locks.values():
            lockers_on.setdefault(id(lock.defender), []).append(lock.attacker)
        plans: list[dict] = []
        for player in all_alive:
            if player.is_live:
                # One entry a person: several may play (LIVE-08).
                plans.extend(p for p in run.live_plans if p["actor"] is player)
                continue
            # MECH-28: a player who keeps its Lock plans nothing else, unless it is
            # Locked itself.
            if locks.aims(player, ctx) and id(player) not in lockers_on:
                player.last_chosen_action = "missile_player"
                continue
            plans.extend(
                self._plan_action(
                    player,
                    all_alive,
                    second,
                    movement_ctx=movement_ctx,
                    lockers=tuple(lockers_on.get(id(player), ())),
                )
            )

        tag_attempts = []
        batch_resupply_requestors = []
        for plan in plans:
            ptype = plan["type"]
            actor = plan["actor"]
            if ptype in ("resupply_ammo", "resupply_lives"):
                self._attempt_resupply(actor, plan["target"], second, ctx)
            elif ptype == "request_resupply":
                batch_resupply_requestors.append(actor)
            elif ptype == "only_move":
                # MOVE-01: map-path movement is the always-on per-tick
                # Advance step below (decoupled from the weighted action
                # roll); the only_move roll only flags this tick's Advance
                # as a single 2× step. Nothing to do here.
                pass
            elif ptype == "hold":
                # MOVE-03: entering/maintaining Overwatch is a Stationary
                # no-op in the dispatch — is_holding (set in plan_action)
                # anchors the player via the _advance_player Stationary
                # predicate, and the Overwatch shots are collected after
                # the Advance loop below (BatchSim-only, ADR-0009).
                pass
            elif ptype == "change_zone":
                # MOVE-01 decision 7: 3-zone fallback only (movement_ctx
                # is None) — keep the weighted _change_zone behaviour.
                self._change_zone(actor, plan.get("zone"))
            elif ptype == "hide":
                self._apply_hide(actor, second)
            elif ptype == "capture_base":
                self._capture_base(
                    actor,
                    plan["base_id"],
                    ctx,
                    second,
                    movement_ctx=plan.get("movement_ctx"),
                )
            elif ptype == "missile":
                # MECH-21: start, hold or retarget the actor's one Lock;
                # start_missile_lock stores it in ctx.missile_locks.
                self._start_missile_lock(
                    actor,
                    plan["target"],
                    second,
                    movement_ctx,
                    ctx=ctx,
                )
            elif ptype == "dodge":
                # MECH-24: one flexibility / 2 roll per live Lock on the
                # actor; a success cancels it (``dodge``), a failure writes
                # nothing. The dodger is Stationary (``_advance_player``).
                resolve_dodge(actor, ctx, second)
            elif ptype == "use_special":
                scheduled = self._use_special(actor, second, all_alive, ctx)
                if scheduled and scheduled[0] == "nuke":
                    pending_nukes.append(
                        PendingNuke(complete_time=scheduled[1], player=scheduled[2])
                    )
                    # MECH-26: the team rolls its Base run as the nuke fires.
                    start_on_nuke_fire(
                        actor,
                        red_players if actor.team_color == "red" else blue_players,
                        int(second),
                        int(scheduled[1]),
                        ctx,
                    )
                    # The enemy team notices from the next tick on (SM5-07,
                    # ``nuke_calls``); it is not told where the Commander is
                    # (CAL #558, 2026-11-07).
            elif ptype == "early_shot":
                # MECH-08: no Hit roll, so it needs no place in the tag pass.
                resolve_early_shot(actor, plan["target"], second, ctx)
            elif ptype == "tag":
                tag_attempts.append(
                    {
                        "attacker": actor,
                        "defender": plan["target"],
                        "overwatch": False,
                        "aimed": plan.get("aimed", False),
                    }
                )

        # MOVE-01: always-on Advance — every non-stationary player advances
        # toward their goal cell every tick, decoupled from the weighted
        # action roll (map path only; movement_ctx is None falls back to
        # the weighted change_zone dispatch above). Runs after the action
        # dispatch so is_hiding (set by the hide branch) and
        # last_chosen_action are final for the stationary check.
        # Order-stable: iterates the already-shuffled all_alive; consumes
        # no RNG (SIM-07/SIM-08 determinism preserved).
        if movement_ctx is not None:
            for actor in all_alive:
                if locks.aims(actor, ctx):  # MECH-28: it stands still
                    continue
                self._advance_player(
                    actor,
                    all_alive,
                    second,
                    movement_ctx,
                    prev_actions.get(id(actor), ""),
                    ctx.events,
                )
            for lock in list(ctx.missile_locks.values()):
                if lock.kept:
                    self._follow_aim(lock, all_alive, second, movement_ctx)
            # MECH-27: then everyone looks where they walk, shoot or expect somebody.
            for actor in all_alive:
                field_of_view.turn(actor, second, movement_ctx)
            # MECH-26b: a pair's pre-run and return Resupply draws, once a
            # tick after the Advance (the shuffled order: serial == parallel).
            tick_draws(int(second), all_alive, ctx)

        # MOVE-03: Overwatch resolution (BatchSimulator-only, ADR-0009).
        # Runs AFTER the Advance loop (so _last_step_cells is final for
        # every mover) and BEFORE _resolve_tag_attempts (so Overwatch
        # shots flow through the SAME deterministic tag path — hit roll,
        # follow-up, victim reaction, last_shot_time — as a deliberate
        # tag, with no duplicated combat logic). Collection / LoS check /
        # dedupe iterate the already-shuffled all_alive and consume NO RNG
        # (SIM-07/SIM-08 internal determinism: serial == parallel).
        tag_attempts.extend(
            self._collect_overwatch_attempts(all_alive, second, movement_ctx)
        )
        # MECH-18: a known enemy who came back into sight this tick is shot at
        # now, by anyone who has not used the tick on something else.
        busy = {id(plan["actor"]) for plan in plans if plan["type"] in _BUSY_PLANS}
        busy.update(id(p) for p in all_alive if p.is_live)  # LIVE-01
        busy.update(id(lock.attacker) for lock in ctx.missile_locks.values())
        tag_attempts.extend(sighting_attempts(all_alive, second, movement_ctx, busy))
        # MECH-09: a Downed enemy a player knows of is shot at as its Reset
        # window opens, by anyone not already firing this tick.
        busy.update(id(attempt["attacker"]) for attempt in tag_attempts)
        tag_attempts.extend(retag_attempts(all_alive, second, movement_ctx, busy))
        # MECH-27 and MECH-22: nobody leaves an enemy standing in its cone for long.
        busy.update(id(attempt["attacker"]) for attempt in tag_attempts)
        tag_attempts.extend(
            field_of_view.trade_attempts(
                all_alive, second, movement_ctx, _get_los_targets, busy
            )
        )

        if batch_resupply_requestors:
            # EventLog candidate: the legacy ``_batch_emit`` lambda
            # and ``_resupply_event_dict`` adapter are gone — the
            # helper takes ``ctx`` and emits through the verbs.
            resolve_resupply_requests(
                batch_resupply_requestors,
                all_alive,
                second,
                movement_ctx,
                ctx=ctx,
            )

        if run.live_plans:
            # LIVE-01: a person's Shots left the gun during the tick, so they land first.
            tag_attempts.sort(key=lambda a: not a.get("aimed", False))
        if tag_attempts:
            self._resolve_tag_attempts(
                tag_attempts,
                second,
                event_log,
                pending_followups,
                pending_reactions,
                movement_ctx,
                all_alive=all_alive,
                ctx=ctx,
            )

        # Accumulate uptime AFTER combat resolves (TIME-01: tick-native,
        # +1 tick per iteration). Membership is recomputed post-combat so a
        # player eliminated this tick is excluded — their last uptime tick
        # is the previous one, making total uptime == was_eliminated_at
        # exactly and reconciling with dead = TICKS_PER_ROUND - elim_tick.
        for p in red_players + blue_players:
            if p.final_lives <= 0 or p.was_eliminated_at <= second:
                continue
            if not p.is_active_at(second) and not p.is_taggable_at(second):
                p.ticks_not_targetable += 1
            elif not p.is_active_at(second):
                p.ticks_reset_window += 1
            else:
                p.ticks_active += 1
                # RV-02: fully active again → the medic reset chain ends.
                p.down_chain_count = 0

        # --- check for team elimination ---
        red_alive = [p for p in red_players if p.final_lives > 0]
        blue_alive = [p for p in blue_players if p.final_lives > 0]
        if not red_alive or not blue_alive:
            run.eliminated_at = second
            if not red_alive:
                for p in blue_alive:
                    self._award_bases(p, ctx, second)
            if not blue_alive:
                for p in red_alive:
                    self._award_bases(p, ctx, second)
            return True
        return False

    def _finish_round(self, run: RoundRun):
        """LIVE-01: settle *run* once its last tick is played; the round's result."""
        red_players, blue_players = run.red_players, run.blue_players
        # CAL-03 rule 6: the round's end ends every Resupply visit still open.
        end_open_visits(red_players + blue_players, self.ROUND_TICKS)

        # TIME-01: guarantee uptime reconciles to exactly TICKS_PER_ROUND per
        # player. If the loop broke early on a team wipe, survivors are credited
        # the remaining ticks as active (they were alive the whole round).
        # Eliminated players' remainder is dead-time (TICKS_PER_ROUND -
        # was_eliminated_at), accounted at report time, so no top-up is needed.
        for p in red_players + blue_players:
            if p.final_lives > 0:
                accounted = (
                    p.ticks_active + p.ticks_not_targetable + p.ticks_reset_window
                )
                if accounted < TICKS_PER_ROUND:
                    p.ticks_active += TICKS_PER_ROUND - accounted

        red_points = sum(p.counters.points_scored for p in red_players)
        blue_points = sum(p.counters.points_scored for p in blue_players)
        red_survivors = sum(1 for p in red_players if p.final_lives > 0)
        blue_survivors = sum(1 for p in blue_players if p.final_lives > 0)
        result = {
            "red_points": red_points,
            "blue_points": blue_points,
            "red_survivors": red_survivors,
            "blue_survivors": blue_survivors,
            "red_eliminated": all(p.final_lives <= 0 for p in red_players),
            "blue_eliminated": all(p.final_lives <= 0 for p in blue_players),
            "eliminated_at": run.eliminated_at,
        }
        return result, red_players, blue_players

    # ------------------------------------------------------------------ #
    # Action planning — reuses weight functions from weights.py
    # ------------------------------------------------------------------ #

    def _plan_action(self, player, all_alive, tick, movement_ctx=None, lockers=()):
        # TIME-01: BatchSimulator is fully tick-native — pass the integer tick
        # and select tick-domain thresholds in the shared planning helpers.
        # MECH-24: ``lockers`` holds the locking players of the live Locks on
        # ``player`` (the tick loop builds it from ``ctx.missile_locks``).
        return plan_action(
            player,
            all_alive,
            tick,
            movement_ctx,
            time_domain="ticks",
            lockers=lockers,
        )

    @staticmethod
    def _apply_hide(actor, second) -> None:
        """A ``hide`` plan. MOVE-08: it does not freeze a Downed player on a
        moving Downed option (Stay hidden is already hiding)."""
        if not plan_is_live(actor, second):
            actor.is_hiding = True

    @staticmethod
    def _hide_goal(
        player, all_alive: list, second: int, movement_ctx
    ) -> tuple[int, int] | None:
        """MECH-23: a hider's goal this tick (its own cell when it stays put),
        or None when ``holds_in_place`` keeps it still. ``holds_in_place`` is
        not consulted while the Downed plan is live (decision 18a): a Downed
        Stay hidden player always walks out of its attacker's sight.

        Recomputed every tick, outside MOVE-04's Goal commitment. At Active the
        Downed plan and the committed goal are cleared here, as ``downed_goal``
        does on the ``choose_goal_cell`` path this one skips. Draws no RNG.
        """
        if getattr(player, "downed_plan", None) is not None and player.is_active_at(
            second
        ):
            player.downed_plan = None
            player._committed_goal = None
        if not plan_is_live(player, second) and holds_in_place(
            player, all_alive, movement_ctx
        ):
            return None
        cell = hide_cell(player, second, movement_ctx)
        # MOVE-10: a Downed player does not stay hidden on a cell in view.
        if cell == (player.cell_row, player.cell_col) and plan_is_live(player, second):
            return flee(player, second, movement_ctx) or cell
        return cell

    def _advance_player(
        self,
        player,
        all_alive,
        second,
        movement_ctx,
        prev_action: str,
        events: EventLog | None = None,
    ) -> None:
        """MOVE-01: always-on goal-directed Advance for one player this tick.

        Mirrors RBS._advance_player. Performed for every non-stationary player
        every tick, independent of the weighted action roll. Stationary set
        (suppress the Advance this tick): ``player.is_holding`` is True, OR this
        tick's chosen action is ``capture_base`` (frozen, anchored to base) or
        ``dodge`` (MECH-24).
        MECH-23: a hider walks to its ``hiding.hide_cell`` at normal speed (see
        ``_hide_goal``). When this tick's action is ``only_move`` the Advance is
        a single 2× step in one astar_advance call. No-op when there is no map
        path.
        MECH-25: a Board flip starts, arrives or ends here first (``tick_flip``,
        rows to *events*); a crossing Medic neither hides nor holds.
        """
        if movement_ctx is None or player.cell_row is None or player.is_live:
            return
        if player.called_by is not None and self._answer_call(
            player, second, movement_ctx, all_alive
        ):
            return
        if player.flip is not None:
            log = events if events is not None else EventLog(persist=False)
            tick_flip(player, second, movement_ctx, log)
            if crossing(player):  # a Down ends a started flip: no live plan
                player.is_hiding = False
                player.is_holding = False
        # MECH-26: a Base run moves on or ends here, Downed or not; a runner
        # neither hides nor holds.
        log = events if events is not None else EventLog(persist=False)
        roll_own_start(player, second, movement_ctx, log, all_alive)  # CAL-06
        if player.base_run is not None:
            tick_base_run(player, second, movement_ctx, all_alive, log)
            if player.base_run is not None:
                player.is_hiding = False
                player.is_holding = False
        chosen = getattr(player, "last_chosen_action", "")
        # Stationary set: holding (MOVE-03 Overwatch — anchored to its current
        # cell watching its sightline), or anchored to a base capture this tick.
        # MOVE-08: while a Downed option is live hold / capture_base rolls do
        # not hold the player still.
        hiding = False
        if plan_is_live(player, second):
            if player.is_hiding:
                # MOVE-08 decisions 13-14: the nuke-cancel exception and the
                # critical-resource seek still pull a Stay hidden player out.
                if overrides_stay_hidden(player, second, all_alive):
                    player.is_hiding = False
                else:
                    hiding = True
        elif getattr(player, "is_holding", False) or chosen in (
            "capture_base",
            "dodge",  # MECH-24: the dodger stands in place
        ):
            return
        elif player.is_hiding:
            hiding = True
        if hiding:
            goal_cell = self._hide_goal(player, all_alive, second, movement_ctx)
            if goal_cell is None:
                return
            multiplier = 1.0
            player.is_jogging = False
        else:
            goal_cell = choose_goal_cell(
                player,
                all_alive,
                movement_ctx.get_spawn_cells(),
                movement_ctx,
                prev_action,
                second,
                time_domain="ticks",
            )
            # only_move = one single 2× step; all other (non-stationary)
            # actions Advance the normal speed-scaled distance while they act.
            multiplier = 2.0 if chosen == "only_move" else 1.0
            # SM5-08: a jog covers less ground and keeps full awareness.
            if goal_cell is not None:
                pace.choose_pace(player, goal_cell, second)
            if player.is_jogging:
                multiplier *= pace.JOG_SPEED
        start = (player.cell_row, player.cell_col)
        self._move_player_in_memory(
            player, second, goal_cell, movement_ctx, multiplier, all_alive
        )
        # MECH-10: grow this player's Trail and their Chases on enemies'
        # Trails. Only when the cell changed: otherwise _last_step_cells may
        # be a previous tick's.
        if (player.cell_row, player.cell_col) != start:
            if not hiding and not player.is_jogging:
                player._sprinted_at = second
            record_step(
                player,
                [start, *player._last_step_cells],
                second,
                all_alive,
                movement_ctx,
            )

    def _follow_aim(self, lock, all_alive: list, second: int, movement_ctx) -> None:
        """MECH-28: the locker steps to where it sees its target again, if it can."""
        player = lock.attacker
        reach = movement_ctx.squares(feet_per_second(player) * locks.FOLLOW_SECONDS)
        cell = locks.sight_step(player, lock.defender, reach, movement_ctx)
        if cell is None:
            return
        start = (player.cell_row, player.cell_col)
        self._move_player_in_memory(
            player, second, cell, movement_ctx, all_alive=all_alive
        )
        if (player.cell_row, player.cell_col) != start:
            step = [start, *player._last_step_cells]
            record_step(player, step, second, all_alive, movement_ctx)

    def _answer_call(self, support, second: int, movement_ctx, all_alive) -> bool:
        """LIVE-01: *support* walks to the live player who called it, until it sees
        them. False once the call is over, and *support* goes back to its own goals."""
        caller = support.called_by
        if caller.final_lives <= 0:
            support.called_by = None
            return False
        start = (support.cell_row, support.cell_col)
        goal = (caller.cell_row, caller.cell_col)
        support.is_hiding = support.is_holding = support.is_jogging = False
        if movement_ctx.can_see(start, goal):
            return True
        self._move_player_in_memory(
            support, second, goal, movement_ctx, all_alive=all_alive
        )
        if (support.cell_row, support.cell_col) != start:
            step = [start, *support._last_step_cells]
            record_step(support, step, second, all_alive, movement_ctx)
        return True

    # NOTE: ``_record_down`` is gone — lifted to
    # ``sim_helpers.down.record_down`` as a pure free function by the
    # shot-resolver consolidation. All callers now pass ``ctx`` (a
    # ``RoundContext``) instead of relying on the RV-02 self-stash.
    # See ``.claude/worktrees/shot-resolver-seam-contract.md``.

    def _move_player_in_memory(
        self,
        player,
        second,
        goal_cell,
        movement_ctx,
        multiplier: float = 1,
        all_alive: list | None = None,
    ):
        if goal_cell is None or player.cell_row is None:
            return
        adj = movement_ctx["adj"]
        current = (player.cell_row, player.cell_col)
        if current == goal_cell or current not in adj:
            return
        # MOVE-08: speed is feet a second on the map's scale, the fraction of
        # a square carried tick to tick (replaces STAT-03's cells per tick).
        # MOVE-01: an only_move roll covers a single 2× step (multiplier=2) in
        # ONE advance call.
        steps = squares_this_tick(player, movement_ctx, multiplier)
        if steps == 0:
            return
        # MOVE-02 (ADR-0008): re-step a goal-keyed cached A* route instead of
        # recomputing full A* every tick. choose_goal_cell still runs every
        # tick upstream (it does no A*); only the PATH is cached here. The 2×
        # only_move multiplier consumes 2×steps cells from the SAME committed
        # route — it is not a recompute trigger. BatchSimulator-only; RBS keeps
        # astar_advance. Consumes no RNG (serial == parallel still holds).
        # MOVE-05: an Advance never ends on a Cell another living player is on.
        occupied = {
            (p.cell_row, p.cell_col)
            for p in all_alive or []
            if p is not player and p.final_lives > 0 and p.cell_row is not None
        }
        next_cell = astar_advance_cached(
            player,
            current,
            goal_cell,
            adj,
            steps,
            all_alive=all_alive,
            tick=second,
            occupied=occupied,
        )
        # Squares walked past the reach, to get by someone, are owed.
        player.move_carry -= max(0, len(player._last_step_cells) - steps)
        if next_cell == current:
            _settle_beside_goal(player, goal_cell, occupied)
            # MOVE-01: record a move only when the cell actually changed. The
            # cache (if any) is preserved so the next tick re-steps the same
            # committed route rather than recomputing.
            return
        player.cell_row, player.cell_col = next_cell
        player.current_zone = zone_from_cell(
            next_cell[0], next_cell[1], movement_ctx["spawn_cells"]
        )
        # MOVE-01: append a compact (start, end, timestamp) entry to the
        # transient movement_trail (no DB column / no migration). _flush_to_db
        # turns these into compact movement GameEvents when a batch round is
        # persisted, mirroring RBS movement-event semantics.
        player.movement_trail.append((current, next_cell, second))
        # Playback overlay: also capture the EXACT cells walked this Advance
        # (the committed-route slice ``astar_advance_cached`` just popped, on
        # ``_last_step_cells`` — intermediate cells + end, excluding ``current``)
        # in lockstep, so the replay map draws the true path instead of an
        # independent per-Advance A* reconstruction. RES-04 / the movement-event
        # flush still read the 3-tuple trail; this parallel list is additive.
        player.movement_routes.append(
            [list(c) for c in (getattr(player, "_last_step_cells", None) or [])]
        )

    def _collect_overwatch_attempts(
        self, all_alive: list, second: int, movement_ctx
    ) -> "list[dict]":
        """MOVE-03: Overwatch tag-attempts for this tick (BatchSim-only, ADR-0009).

        Called AFTER the Advance loop (so every mover's ``_last_step_cells`` is
        final) and BEFORE ``_resolve_tag_attempts`` (so Overwatch shots flow
        through the SAME deterministic tag path — hit roll, follow-up, victim
        reaction, ``last_shot_time`` — as a deliberate tag, no duplicated combat
        logic). Returns a list of ``{"attacker", "defender", "overwatch": True}``
        dicts to be appended to the tick's ``tag_attempts``.

        Collection / LoS check / dedupe iterate the already-shuffled
        ``all_alive`` and consume **no RNG** (SIM-07/SIM-08 internal
        determinism: serial == parallel). Returns ``[]`` on the 3-zone fallback
        (``movement_ctx is None``) — Overwatch needs cell LoS.

        Provenance scope: only the *initiating* Overwatch shot is flagged
        ``overwatch`` in event metadata. Any Follow-up / Reaction shots it
        chains via ``_resolve_tag_attempts`` are ordinary shots and remain
        unmarked by design (ADR-0009) — revisit only if per-chain Overwatch
        analytics are ever required.
        """
        if movement_ctx is None:
            return []
        # Live holder pool (enemy-agnostic; filtered per mover below).
        holders = [
            h
            for h in all_alive
            if getattr(h, "is_holding", False)
            and h.cell_row is not None
            and h.final_lives > 0
            and h.final_shots > 0
            and h.is_active_at(second)
            and h.is_taggable_at(second)
        ]
        if not holders:
            return []
        # Per-tick dedupe: a normal holder fires at most ONE Overwatch shot per
        # tick. A rapid-fire Scout holder (special active → shot_cooldown == 0)
        # may fire at every crossing enemy, so it is exempt from the dedupe set.
        attempts: list = []
        fired_holder_ids: set = set()
        for mover in all_alive:
            # SM5-02: a mover in its Not-targetable window draws no Overwatch.
            if mover.cell_row is None or not mover.is_taggable_at(second):
                continue
            # An enemy draws Overwatch if it is currently *in* the holder's LoS
            # OR its Advance this tick crossed it. _last_step_cells is the
            # popped committed-route slice (intermediate + end) — the
            # "moved *through* LoS in one Advance" guarantee (ADR-0009); the
            # current cell covers a stationary / just-arrived enemy. Dedup
            # while preserving order so the LoS scan is stable.
            traversed = getattr(mover, "_last_step_cells", []) or []
            check_cells = list(
                dict.fromkeys(
                    [tuple(c) for c in traversed] + [(mover.cell_row, mover.cell_col)]
                )
            )
            for h in holders:
                if h.team_color == mover.team_color or h is mover:
                    continue
                is_rapid_scout = h.role == "scout" and h.special_active_until > second
                if not is_rapid_scout and id(h) in fired_holder_ids:
                    continue
                # MECH-10: a barred mover draws no Overwatch, so it does not
                # use up the holder's one shot this tick.
                if not may_tag(h, mover, second) or same_target_barred(
                    h, mover, second
                ):
                    continue
                # Shot-cooldown gate: free shot when cooldown is 0, else require
                # the gap to have elapsed.
                # CAL-02a bug B (2026-11-08): ``second`` and ``last_shot_time``
                # are ticks here, so the seconds cooldown is converted to whole
                # ticks before the comparison (Heavy 2, others 1, rapid Scout 0).
                h_cd = cooldown_ticks(h, second)
                if not (h_cd == 0 or (second - h.last_shot_time) >= h_cd):
                    continue
                holder_cell = (h.cell_row, h.cell_col)
                if any(
                    movement_ctx.can_see(holder_cell, tc)
                    and field_of_view.in_cone(h, tc, movement_ctx)
                    for tc in check_cells
                ):
                    attempts.append(
                        {"attacker": h, "defender": mover, "overwatch": True}
                    )
                    if not is_rapid_scout:
                        fired_holder_ids.add(id(h))
        return attempts

    # ------------------------------------------------------------------ #
    # Action resolution (no DB writes)
    # ------------------------------------------------------------------ #

    def _resolve_tag_attempts(
        self,
        attempts,
        second,
        event_log=None,
        pending_followups=None,
        pending_reactions=None,
        movement_ctx=None,
        all_alive=None,
        ctx: RoundContext | None = None,
    ):
        """Thin wrapper: dispatch each per-tick tag attempt to ``resolve_shot``.

        Shot-resolver consolidation: the 450-line per-attempt resolution
        body (initial-tag + immediate-reaction + immediate-follow-up
        loops, each duplicating the Shot → Hit → Tag → Down ladder) is
        gone. ``resolve_shot`` owns the 10 phases, the reaction-roll
        scheduling at phase 9, and the follow-up-roll chaining at phase
        10 (recursive when the cooldown rounds to 0 ticks).

        ``ctx`` is the per-round ``RoundContext`` built by
        ``_simulate_round``. The legacy kwargs (``event_log`` /
        ``pending_followups`` / ``pending_reactions`` / ``movement_ctx``
        / ``all_alive``) are still accepted for backward compatibility
        with tests that call the method directly; when ``ctx`` is not
        passed, one is synthesised from the legacy kwargs so the
        ``record_down`` chokepoint and the shot resolver see consistent
        state. The Overwatch ``kind`` is picked off ``a.get("overwatch")``
        — Overwatch attempts otherwise dispatch through the same
        initial-tag path (MOVE-03 / ADR-0009).
        """
        if ctx is None:
            if event_log is None:
                events_log = EventLog(persist=False)
            else:
                events_log = EventLog(persist=True, buffer=event_log)
            ctx = RoundContext(
                events=events_log,
                pending_nukes=[],
                pending_followups=(
                    pending_followups if pending_followups is not None else []
                ),
                pending_reactions=(
                    pending_reactions if pending_reactions is not None else []
                ),
                all_alive=all_alive if all_alive is not None else [],
                movement_ctx=movement_ctx,
            )
        for a in attempts:
            kind = (
                SHOT_KIND_OVERWATCH if a.get("overwatch", False) else SHOT_KIND_INITIAL
            )
            resolve_shot(
                a["attacker"],
                a["defender"],
                second,
                kind=kind,
                ctx=ctx,
                aimed=a.get("aimed", False),
            )

    def _attempt_resupply(self, tagger, teammate, second, ctx: RoundContext):
        _attempt_resupply_shared(tagger, teammate, second, ctx=ctx)

    def _change_zone(self, player, towards=None):
        if player.current_zone == 1:
            player.current_zone = (
                towards if towards in (0, 2) else random.choice([0, 2])
            )
        else:
            player.current_zone = 1

    def _capture_base(
        self,
        player,
        base_id,
        ctx: RoundContext | None = None,
        second=0,
        movement_ctx=None,
    ):
        # ``ctx`` defaults to a fresh null-context for direct test
        # callsites (e.g. ``BatchSimulator()._capture_base(player, 14,
        # movement_ctx=ctx)`` in test_map.py) that don't care about
        # emits and want minimal setup.
        if ctx is None:
            ctx = RoundContext()
        _capture_base_shared(player, base_id, second, movement_ctx, ctx=ctx)

    def _award_bases(self, player, ctx: RoundContext | None = None, second=0):
        if ctx is None:
            ctx = RoundContext()
        _award_bases_shared(player, second, ctx=ctx)

    def _start_missile_lock(
        self,
        attacker,
        defender,
        second,
        movement_ctx=None,
        *,
        ctx: RoundContext | None = None,
    ):
        if ctx is None:
            ctx = RoundContext()
        return _start_missile_lock_shared(
            attacker, defender, second, movement_ctx, ctx=ctx
        )

    def _advance_missile_locks(self, tick: int, ctx: RoundContext) -> None:
        """MECH-21: advance every Lock once, at the top of the tick.

        Over a copy of ``ctx.missile_locks`` (insertion order), skipping a
        lock an earlier launch this pass already cancelled: ``"sight"``
        cancels; on ``"launch"``, after the gates, the lock is removed, then
        ``_complete_missile`` spends the missile and lands it. MECH-24: a launch
        rolls no dodge and draws no RNG; the target dodges with the Dodge
        Action (``resolve_dodge``, in the dispatch).
        """
        for lock in list(ctx.missile_locks.values()):
            # An earlier launch this pass can Down a player and so cancel a
            # lock further down the copy (record_down); skip it.
            if ctx.missile_locks.get(lock.attacker.player_id) is not lock:
                continue
            result = _tick_missile_lock_shared(lock, tick, ctx.movement_ctx)
            if result == "sight":
                cancel_missile_lock(ctx, lock.attacker, tick, "sight")
            elif result == "launch":
                # Every lock ends in exactly one row (spec #583): a launch the
                # gates refuse cancels. ``record_down``
                # already ends most of these; this catches the rest.
                if not (
                    lock.attacker.is_active_at(tick)
                    and lock.defender.is_taggable_at(tick)
                ):
                    cancel_missile_lock(ctx, lock.attacker, tick, "down")
                    continue
                if not may_tag(lock.attacker, lock.defender, tick):
                    # The Follow rule takes the target off the locker's sights.
                    cancel_missile_lock(ctx, lock.attacker, tick, "sight")
                    continue
                del ctx.missile_locks[lock.attacker.player_id]
                self._complete_missile(lock.attacker, lock.defender, tick, ctx)

    def _complete_missile(
        self,
        attacker,
        defender,
        second,
        ctx: RoundContext | None = None,
    ):
        # MECH-21 (ADR-0050): the launch. It spends the missile and always
        # hits, writing ``missiled`` at the launch tick (lock start +
        # LOCK_TICKS). MECH-24: a Dodge ends a Lock earlier, in the dispatch.
        if (
            attacker.is_active_at(second)
            and defender.is_taggable_at(second)
            and may_tag(attacker, defender, second)  # MECH-10 Follow rule
        ):
            if not defender.is_active_at(second) and defender.is_taggable_at(second):
                defender.counters.times_tagged_in_reset_window += 1
            defender.shields = defender.max_shields
            defender.counters.points_scored -= 100
            defender.final_lives = max(0, defender.final_lives - 2)
            if defender.final_lives <= 0:
                defender.was_eliminated_at = second
                if ctx is not None:
                    ctx.events.elimination(
                        attacker, defender, int(second), action="missile"
                    )
            record_down(defender, second, ctx, tagger=attacker)
            defender.counters.times_missiled += 1

            # MECH-09: the Same-target rule.
            attacker.last_tagged_id = defender.tag_id_key
            defender.last_hit_by = attacker.tag_id_key
            attacker.counters.points_scored += 500
            attacker.counters.missile_points += 500
            # MECH-21: the missile is spent here, at launch, and only here (a
            # second spend once capped a 5-missile player at 3 landed, #560).
            attacker.final_missiles -= 1
            attacker.counters.missiles_landed += 1
            if attacker.role != "heavy":
                attacker.final_special = min(
                    attacker.max_special, attacker.final_special + 2
                )
            if ctx is not None:
                ctx.events.missiled(
                    attacker,
                    defender,
                    int(second),
                    friendly_fire=(attacker.team_color == defender.team_color),
                )

    def _use_special(self, player, second, all_alive, ctx: RoundContext | None = None):
        if not (
            player.can_use_special
            and player.final_lives > 0
            and player.is_active_at(second)
        ):
            return None
        player.counters.specials_used += 1
        if player.role == "commander":
            player.final_special -= player.special_cost
            nuke_arming.fuse_lit(player)  # spend the SP bank, roll the resupply slip
            # TIME-01: nuke fuse is 4-7 s -> 8-14 ticks (tick-native).
            countdown = random.randint(8, 14)
            player.special_active_until = second + countdown
            if ctx is not None:
                ctx.events.special(
                    player,
                    second,
                    description=f"{player.name} activates nuke",
                    metadata_extras={"fires_at": second + countdown},
                )
            return ("nuke", second + countdown, player)
        elif player.role == "scout":
            player.final_special -= player.special_cost
            # TIME-01: rapid fire lasts the whole round (tick-native sentinel).
            player.special_active_until = TICKS_PER_ROUND
            if ctx is not None:
                ctx.events.special(
                    player,
                    second,
                    description=f"{player.name} activates rapid fire",
                )
        elif player.role == "medic":
            player.final_special -= player.special_cost
            heal_chart = {"commander": 4, "heavy": 3, "scout": 5, "ammo": 2, "medic": 0}
            # RES-02b: collect affected teammates (excluding the medic actor)
            # so the event metadata carries per-target post-heal snapshots.
            healed_mates: list = []
            for mate in all_alive:
                if mate.team_color == player.team_color and mate.is_active_at(second):
                    amount = heal_chart.get(mate.role, 0)
                    pre_lives = mate.final_lives
                    mate.final_lives = min(mate.max_lives, mate.final_lives + amount)
                    if mate is not player:
                        healed_mates.append((mate, mate.final_lives - pre_lives))
            if ctx is not None:
                ctx.events.special(
                    player,
                    second,
                    description=f"{player.name} team heal special",
                    metadata_extras={
                        "targets": [
                            {
                                "pid": m.player_id,
                                "name": m.name,
                                "lives_delta": delta,
                                "shots": m.final_shots,
                                "lives": m.final_lives,
                                "points": m.counters.points_scored,
                            }
                            for m, delta in healed_mates
                        ],
                    },
                )
        elif player.role == "ammo":
            player.final_special -= player.special_cost
            shot_chart = {
                "commander": 5,
                "heavy": 5,
                "scout": 10,
                "medic": 5,
                "ammo": 0,
            }
            # RES-02b: collect affected teammates (excluding the ammo actor)
            # so the event metadata carries per-target post-resupply snapshots.
            resupplied_mates: list = []
            for mate in all_alive:
                if mate.team_color == player.team_color and mate.is_active_at(second):
                    amount = shot_chart.get(mate.role, 0)
                    pre_shots = mate.final_shots
                    mate.final_shots = min(mate.max_shots, mate.final_shots + amount)
                    if mate is not player:
                        resupplied_mates.append((mate, mate.final_shots - pre_shots))
            if ctx is not None:
                ctx.events.special(
                    player,
                    second,
                    description=f"{player.name} team ammo special",
                    metadata_extras={
                        "targets": [
                            {
                                "pid": m.player_id,
                                "name": m.name,
                                "shots_delta": delta,
                                "shots": m.final_shots,
                                "lives": m.final_lives,
                                "points": m.counters.points_scored,
                            }
                            for m, delta in resupplied_mates
                        ],
                    },
                )
        return None

    def _complete_nuke(
        self,
        player,
        second,
        opposing_players,
        ctx: RoundContext | None = None,
    ):
        if player.is_active_at(second) and player.final_lives > 0:
            player.counters.points_scored += 500
            if ctx is not None:
                # RES-02b: build per-opp post-detonation snapshots BEFORE the
                # mutation loop so the detonation special event can carry the
                # post-event target values, while preserving the historical
                # emit order (detonation special first, then per-opp eliminations).
                projected_targets: list = []
                for opp in opposing_players:
                    if opp.final_lives <= 0:
                        continue
                    lives_taken = min(opp.final_lives, 3)
                    projected_targets.append(
                        {
                            "pid": opp.player_id,
                            "name": opp.name,
                            "lives_delta": -lives_taken,
                            "shots": opp.final_shots,
                            "lives": opp.final_lives - lives_taken,
                            "points": opp.counters.points_scored,
                        }
                    )
                ctx.events.special(
                    player,
                    second,
                    description=f"{player.name} nuke detonates",
                    points=500,
                    metadata_extras={"targets": projected_targets},
                )
            for opp in opposing_players:
                if opp.final_lives <= 0:
                    continue
                lives_taken = min(opp.final_lives, 3)
                opp.final_lives -= lives_taken
                # CAL-03: a Downed enemy loses its lives too, and they count.
                opp.counters.lives_lost_to_nukes += lives_taken
                record_down(opp, second, ctx, tagger=player)
                opp.shields = opp.max_shields
                if opp.role == "commander" and opp.special_active_until > second:
                    opp.special_active_until = 0
                if opp.final_lives <= 0:
                    opp.was_eliminated_at = second
                    if ctx is not None:
                        ctx.events.elimination(player, opp, second, action="nuke")

    # ------------------------------------------------------------------ #
    # Seed-based exact replay and DB persistence
    # ------------------------------------------------------------------ #

    def replay_round(
        self,
        red_roster,
        blue_roster,
        seed: int,
        flipped: bool,
        movement_ctx=None,
        *,
        fidelity: str = "full",
    ):
        """Replay one round from a stored (seed, orientation) pair.

        SIM-08: ``flipped`` is the orientation carried alongside the seed.
        ``red_roster`` / ``blue_roster`` are the canonical team rosters; when
        ``flipped`` is ``True`` they are swapped before ``_simulate_round`` so
        the replayed game is byte-identical to the one ``run()`` scored under
        the same (seed, orientation). The returned ``red_players`` /
        ``blue_players`` therefore reflect the ACTUAL physical sides simulated
        (a flipped game's ``red_players`` are the team_blue roster's players).

        GEN-01: ``fidelity`` chooses whether to collect an event buffer. At
        ``scores`` no buffer is collected (``event_log=None`` → the
        null-object EventLog), so the returned ``events`` is ``None``;
        ``save_games`` then flushes at ``scores`` with no combat/movement
        rows. Defaults to ``full`` so existing direct callers are unchanged.
        """
        events: list | None
        if FIDELITY_RANK[fidelity] >= FIDELITY_RANK["combat"]:
            events = []
        else:
            events = None
        random.seed(seed)
        if flipped:
            sim_red, sim_blue = blue_roster, red_roster
        else:
            sim_red, sim_blue = red_roster, blue_roster
        result, red_players, blue_players = self._simulate_round(
            sim_red, sim_blue, event_log=events, movement_ctx=movement_ctx
        )
        return result, red_players, blue_players, events

    def save_games(
        self,
        team_red,
        team_blue,
        seeds: list[tuple[int, bool]],
        n,
        *,
        arena_map=None,
        fidelity: str = "scores",
    ):
        """Replay and persist n games from carried (seed, orientation) pairs.

        SIM-08: ``seeds`` is a list of ``(seed, flipped)`` pairs. Session
        round-trips turn tuples into lists, so each pair is unpacked
        defensively to accept either shape. When a game was flipped, the team
        that physically played red is ``team_blue`` (the argument): the
        rosters are swapped into ``replay_round`` and the Team objects are
        swapped into ``_flush_to_db`` so the persisted ``GameRound.team_red``
        / ``team_blue`` and every ``PlayerRoundState.team_color`` match the
        sides actually simulated. The actual-sides storage implicitly encodes
        the orientation — no new column or migration is required.
        """
        red_roster = list(team_red.active_roster)
        blue_roster = list(team_blue.active_roster)
        movement_ctx, zone_size = load_map_context(arena_map)
        saved = []
        for pair in seeds[:n]:
            seed, flipped = pair  # tuple or 2-element list (session-safe)
            flipped = bool(flipped)
            result, red_players, blue_players, events = self.replay_round(
                red_roster,
                blue_roster,
                seed,
                flipped,
                movement_ctx=movement_ctx,
                fidelity=fidelity,
            )
            # SIM-08: persist the ACTUAL sides. red_players/blue_players from
            # replay_round are already the physical sides; pass the matching
            # Team objects so GameRound FKs and PlayerRoundState.team_color
            # stay consistent with the simulated round.
            if flipped:
                db_team_red, db_team_blue = team_blue, team_red
            else:
                db_team_red, db_team_blue = team_red, team_blue
            # SIM-09: persist arena_map / zone_size on every saved round so
            # batch-saved games carry the same map metadata as match-path and
            # single-round-path games.
            gr = self._flush_to_db(
                db_team_red,
                db_team_blue,
                result,
                red_players,
                blue_players,
                events,
                rng_seed=seed,
                movement_ctx=movement_ctx,
                arena_map=arena_map,
                zone_size=zone_size,
                fidelity=fidelity,
            )
            saved.append(gr)
        return saved

    def _flush_to_db(
        self,
        team_red,
        team_blue,
        result,
        red_players,
        blue_players,
        events,
        *,
        rng_seed: int | None = None,
        movement_ctx=None,
        match=None,
        round_number: int = 1,
        arena_map=None,
        zone_size: int | None = None,
        fidelity: str = "scores",
    ):
        """Thin delegator onto :func:`persistence.flush_to_db`.

        Preserves the historical method-on-class call site (every caller
        in this module + the SIM-09 view-path helpers + ``save_games``)
        while the ORM serialisation body lives in the
        ``persistence`` sibling module. The
        ``@transaction.atomic`` decorator stays on the persistence
        function so the persistence boundary is unchanged.
        """
        return persistence.flush_to_db(
            team_red,
            team_blue,
            result,
            red_players,
            blue_players,
            events,
            role_starting_resources=self.ROLE_STARTING_RESOURCES,
            rng_seed=rng_seed,
            movement_ctx=movement_ctx,
            match=match,
            round_number=round_number,
            arena_map=arena_map,
            zone_size=zone_size,
            fidelity=fidelity,
        )
