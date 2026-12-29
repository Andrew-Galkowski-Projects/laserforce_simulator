"""Measure how players move, choose goals and use Actions over seeded rounds.

The numbers behind a simulation behaviour decision, ``round_probe``'s engine: per
Role the time in each Mode, where goals come from, the time not Active, the distance
to the Role's target, mean points, what the Role does with its Actions, Tags made and
Eliminations, plus goal sharing per seed. CAL-02 (#567) added the tag measures: times
tagged, shots fired, Downs given and taken, Active share, Tags per Active minute,
Reaction and Follow-up shots, enemies on the floor per Active roll, shot cadence, and the
who-tags-whom and who-Downs-whom matrices. CAL-03a (#589) added the support measures:
survival by minute, minutes in play, Tag Downs per minute in play, lives lost by
cause, life Resupplies received, doubles, hit ratio, shot-first, Resupply visits and
Tags per round. CAL-04a (#599) added the engine's own visits (starts, end reasons,
arrival and readiness), the lives lost per minute band and the Medic-Ammo distance.
MECH-24c (#614) added the missile Locks: Locks and missiles per locker Role,
conversion and endings by the target's state, and the dodge's pick and success.
MECH-25b (#619) added the Board flips, MECH-26c (#626) the Base runs: runs per
support-round, captures near an allied nuke, endings, Downs by phase, the pair
draws, Resupplies near a nuke, leg ticks and the staging reach. MOVE-10 and MECH-18 added
the watched Downed ticks and the re-sightings. Each measure is pooled over the rounds and kept per round. Read-only: it observes
``plan_action``, ``choose_goal_cell``, the capture, ``resolve_shot``, the Lock
start, its cancel row, ``resolve_dodge``, the missile launch, the nuke, the two
Resupply events, ``resupply_visit.visit_step`` and
``resupply_visit.end_visit`` without drawing from the RNG, so a seed plays the same
round as it would unobserved. One round is one task, so ``workers`` processes give
the serial numbers.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import sqrt
from statistics import median, stdev
from typing import Any, Callable, Iterable, Literal, Mapping, Sequence, get_args

from matches.sim_helpers import base_run, board_flip, resupply_visit, support_survival
from matches.sim_helpers import shot as shot_module
from matches.sim_helpers.base_run import NUKE_WINDOW_TICKS, PAIR_DRAW_OUTCOMES
from matches.sim_helpers.combat import _CHOICES
from matches.sim_helpers.parallel_worker import worker_django_init
from matches.sim_helpers.event_log import EventLog
from matches.sim_helpers.pending_events import LOCK_CANCEL_REASONS
from matches.sim_helpers.time_constants import SURVIVED_SENTINEL, TICK_SECONDS
from matches.simulation import BatchSimulator, entrypoints
from matches.simulation.entrypoints import _SIMULATION_STATS, _PlayerData
from teams.models import Player

_TARGETS: dict[str, tuple[str, tuple[str, ...], bool]] = {
    # role: (label, the roles measured to, whether they are on the other team)
    "commander": ("enemy Medic/Ammo", ("medic", "ammo"), True),
    "heavy": ("enemy Medic/Ammo", ("medic", "ammo"), True),
    "scout": ("enemy Medic/Ammo", ("medic", "ammo"), True),
    "medic": ("own Heavy", ("heavy",), False),
    "ammo": ("own Heavy", ("heavy",), False),
}
_ROSTER_SLOTS = ("commander", "heavy", "scout", "scout", "medic", "ammo")
_GOAL_SOURCES = ("action", "positioning", "override")
# Still %: a hold or a capture_base roll anchors the player for the tick. A hider
# (is_hiding, or a hide roll, before is_hiding reads True) walks to its hide cell
# since MECH-23, so on a map it is still only on a tick its Advance did not move it.
_RESUPPLY_PLANS = ("resupply_ammo", "resupply_lives")

# A lineup: the red and the blue roster, each ``(role, _PlayerData)`` pairs.
Lineup = tuple[Sequence[tuple[str, _PlayerData]], Sequence[tuple[str, _PlayerData]]]


_ROLES = ("commander", "heavy", "scout", "ammo", "medic")
# Shot cadence bins (ticks between a player's consecutive shots): upper bound, label.
_CADENCE_BINS: tuple[tuple[int, str], ...] = (
    (1, "<=1t"),
    (2, "2t"),
    (4, "3-4t"),
    (10, "5-10t"),
    (20, "11-20t"),
    (60, "21-60t"),
    (120, "61-120t"),
    (10**9, "120t+"),
)
TICKS_PER_MINUTE = 120
# CAL-03a (#589) measure windows, in ticks (a tick is 0.5 s).
SURVIVAL_MINUTES = (5, 7, 9, 11)
DOUBLE_PAIR_TICKS = 2  # a life + shot pair to one receiver within 1 s is a double
VISIT_GAP_TICKS = 30  # Resupplies with no gap above 15 s are one visit
SHOT_FIRST_TICKS = 4  # the defender Tagged its attacker in the 2 s before the Down
# CAL-04a (#599): the minute bands of the lives lost, as (end tick, label).
LIFE_BANDS: tuple[tuple[int, str], ...] = (
    (5 * TICKS_PER_MINUTE, "0-5"),
    (7 * TICKS_PER_MINUTE, "5-7"),
    (9 * TICKS_PER_MINUTE, "7-9"),
    (11 * TICKS_PER_MINUTE, "9-11"),
    (10**9, "11-15"),
)
LIFE_CAUSES = ("tag", "missile", "nuke")
# Why an arrival found its supports not ready; one arrival can count several.
NOT_READY_CAUSES = (
    "medic not Active",
    "medic unseen",
    "ammo not Active",
    "ammo unseen",
)
VISIT_ENDS: tuple[str, ...] = get_args(resupply_visit.VisitEnd)
# MECH-24c (#614): the Roles that Lock, the target's state at the Lock start
# (``active``, else ``reset``: Taggable in the Reset window), and how a Lock ends
# (a launched missile, or a ``lock_cancelled`` reason).
LOCKER_ROLES = ("commander", "heavy")
TARGET_STATES = ("active", "reset")
LOCK_ENDS: tuple[str, ...] = ("missile", *LOCK_CANCEL_REASONS)
# The endings shares add ``open``: a Lock still live when the round ends.
LOCK_OUTCOMES: tuple[str, ...] = (*LOCK_ENDS, "open")


@dataclass(frozen=True)
class Measure:
    """A per-player-round number: its mean and its standard error over the
    player-rounds (0.0 with fewer than two)."""

    mean: float
    se: float


@dataclass(frozen=True)
class Cadence:
    """Ticks between a player's consecutive shots: the median (None with no gap)
    and the share of the gaps in each bin of ``_CADENCE_BINS``."""

    median: float | None
    bin_share: dict[str, float]
    gaps: int


@dataclass(frozen=True)
class VisitMeasures:
    """CAL-03a: a receiver's Resupply visits (Resupplies with no gap above
    ``VISIT_GAP_TICKS``). ``per_round`` is over player-rounds, the per-visit
    numbers over visits and the gap (seconds, to the next visit) over gaps;
    ``median_gap_seconds`` is None with no gap."""

    per_round: Measure
    resupplies_per_visit: Measure
    doubles_per_visit: Measure
    gap_seconds: Measure
    median_gap_seconds: float | None


@dataclass(frozen=True)
class EngineVisitMeasures:
    """CAL-04a (#599): the engine's own Resupply visits (``player.visit``), each
    share a % with its cluster standard error over player-rounds. Starts are per
    player-round (critical: Lives or Shots at ``VISIT_SEEK_SHARE`` of the cap or
    less at the start); ``end_share`` is over visits, one entry per ``VisitEnd``;
    ``never_arrived`` is over visits; ``ready_at_arrival``, ``supports_apart`` and
    ``ready_later`` are over arrivals (``supports_apart`` over those with both
    supports living); ``not_ready_causes`` is over the arrivals not ready."""

    normal_starts: Measure
    critical_starts: Measure
    end_share: dict[str, Measure]
    median_ticks_to_arrive: float | None
    never_arrived: Measure
    ready_at_arrival: Measure
    not_ready_causes: dict[str, Measure]
    supports_apart: Measure
    ready_later: Measure


@dataclass(frozen=True)
class RoleMeasures:
    """One Role's numbers; every share is 0.0 to 1.0."""

    mode_share: dict[str, float]
    goal_share: dict[str, float]
    not_active_share: float
    target: str
    squares_to_target: float
    mean_points: float
    action_share: dict[str, float]
    empty_roll_share: dict[str, float]
    still_share: float
    hold_share: float
    hold_run: float
    tags_per_round: float
    tags_made_per_round: float
    resupplies_per_round: float
    captures_per_round: float
    eliminated_share: float
    # The mean tick of the player-rounds that ended Eliminated; None with none.
    elimination_tick: float | None
    # CAL-02: the tag measures, per player-round.
    times_tagged: Measure
    shots_fired: Measure
    downs_given: Measure
    downs_taken: Measure
    active_share: Measure
    tags_per_active_minute: Measure
    reaction_shots: Measure
    follow_up_shots: Measure
    enemies_on_floor_per_active_roll: Measure
    # Mode ticks over the round's ticks (``mode_share`` is over the Mode ticks).
    mode_round_share: dict[str, float]
    cadence: Cadence
    # CAL-03a (#589), per player-round: % still in play at each minute of
    # ``SURVIVAL_MINUTES``; minutes in play (to the Elimination or the team wipe);
    # Tag Downs given per minute in play; lives lost per cause (``tag``,
    # ``missile``, ``nuke``); life Resupplies received.
    survival: dict[int, Measure]
    minutes_in_play: Measure
    tag_downs_per_minute_in_play: Measure
    lives_lost: dict[str, Measure]
    life_resupplies: Measure
    # Ratios over player-rounds with a cluster standard error: doubles as a % of
    # the Resupply episodes received (a double is one), Tags made on enemies over
    # times Tagged by enemies, and the % of enemy Tag Downs taken shot first.
    doubles_share: Measure
    hit_ratio: Measure
    shot_first_share: Measure
    visits: VisitMeasures
    # CAL-04a (#599): the engine's visits; lives lost per cause (``LIFE_CAUSES``)
    # per minute band (``LIFE_BANDS``), per player-round; and, over the Active
    # plans of an Ammo with a living Medic, the median Chebyshev squares to it
    # (None with no plan), the % above ``LEASH_SQUARES`` and the plans counted.
    engine_visits: EngineVisitMeasures
    lives_by_band: dict[str, dict[str, Measure]]
    medic_distance_median: float | None
    medic_distance_far: Measure
    medic_distance_plans: int


@dataclass(frozen=True)
class LockMeasures:
    """MECH-24c (#614): the missile Locks. The per-round counts are one value
    per round in seed order, keyed by locker Role (``LOCKER_ROLES``), both
    teams: Locks started, missiles launched, and missiles per player-round of
    that Role. ``all_locks`` is every Lock per round."""

    locks: dict[str, tuple[float, ...]] = field(default_factory=dict)
    missiles: dict[str, tuple[float, ...]] = field(default_factory=dict)
    missiles_per_player: dict[str, tuple[float, ...]] = field(default_factory=dict)
    all_locks: tuple[float, ...] = ()
    # Percentages with a cluster-robust error over the rounds. ``conversion``
    # (missiles / Locks) is keyed ``all`` and by ``TARGET_STATES``;
    # ``state_share`` is the % of Locks on each target state.
    conversion: dict[str, Measure] = field(default_factory=dict)
    state_share: dict[str, Measure] = field(default_factory=dict)
    # Scope (``all`` or a target state) to each ``LOCK_OUTCOMES`` entry, as a %
    # of that scope's Locks, so a scope's shares add to 100.
    endings: dict[str, dict[str, Measure]] = field(default_factory=dict)
    # By the target's state at the plan (the roll) tick: the dodge plans over
    # the locked plans (``plan_action`` with ``lockers``), and the successful
    # ``resolve_dodge`` rolls over the rolls, with the counts they are over.
    dodge_pick: dict[str, Measure] = field(default_factory=dict)
    dodge_success: dict[str, Measure] = field(default_factory=dict)
    locked_plans: dict[str, int] = field(default_factory=dict)
    dodge_rolls: dict[str, int] = field(default_factory=dict)


FLIP_ENDINGS = (*board_flip.FLIP_END_REASONS, "round_end")


@dataclass(frozen=True)
class FlipMeasures:
    """MECH-25b (#619): the Board flips. ``per_medic`` is one value per round
    in seed order, the flips started over the round's Medics; ``most_per_medic``
    the most any one Medic started in a round. ``endings`` is each
    ``FLIP_ENDINGS`` entry as a % of the started flips (``round_end``: still
    open at the end), with a cluster-robust error over the rounds.
    ``arrive_ticks`` is the ticks from the start to the arrival over the
    ``arrivals`` flips that arrived."""

    per_medic: tuple[float, ...] = ()
    most_per_medic: int = 0
    endings: dict[str, Measure] = field(default_factory=dict)
    arrive_ticks: Measure = Measure(0.0, 0.0)
    arrivals: int = 0


BASE_RUN_ENDINGS = (*base_run.BASE_RUN_END_REASONS, "round_end")
# MECH-26c (#626): the runs counted per support-round, as (trigger, role).
RUN_KINDS: tuple[tuple[str, str], ...] = (
    ("nuke", "medic"),
    ("nuke", "ammo"),
    ("streak", "medic"),
    ("streak", "ammo"),
    ("own", "medic"),  # CAL-06
    ("own", "ammo"),
)
# Where a run was when a Down ended it: a nuke run in the fuse, in the
# ``NUKE_WINDOW_TICKS`` after detonation, outbound after them, or returning;
# a streak run or one of its own (CAL-06) anywhere.
DOWN_PHASES = ("fuse", "window", "outbound", "return", "streak", "own")
PAIR_DRAWS = ("pre", "return")
NUKE_FOLLOW_TICKS = 60  # a nuke "followed" by a support capture this soon after
NUKE_NEAR_TICKS = 20  # a support capture "near" an allied detonation
NUKE_RESUPPLY_AFTER_TICKS = 20  # Resupplies counted from fire to detonation + this


@dataclass(frozen=True)
class BaseRunMeasures:
    """MECH-26c (#626): the Base runs. ``runs_per_support`` is one value per
    round in seed order, keyed ``"<trigger> <role>"`` (``RUN_KINDS``): the
    runs over the round's players of that role. ``taken_per_run`` is the live
    captures each run made while it lived, over ``runs``. The shares are % with
    a cluster-robust error over the rounds: ``nukes_followed`` is the mean of
    the per-round shares of detonated allied nukes followed within
    ``NUKE_FOLLOW_TICKS`` by a support live capture (over the rounds with a
    nuke), ``nukes_followed_pooled`` the pooled share over ``nukes``;
    ``near_nuke_captures`` the support captures within ``NUKE_NEAR_TICKS`` after
    an allied detonation, by role, over ``support_captures``; ``endings`` each
    ``BASE_RUN_ENDINGS`` entry over the runs; ``downs_by_phase`` the Downs that
    ended a run, by ``DOWN_PHASES`` (the nuke phases over the nuke runs,
    ``streak`` over the streak runs). ``draws`` counts each pair draw (pre-run,
    return) by ``PAIR_DRAW_OUTCOMES``. ``resupplies_near_nuke`` is per round
    per team, every landed Resupply from an allied nuke's fire to its detonation
    plus ``NUKE_RESUPPLY_AFTER_TICKS``. ``leg_ticks`` is a leg's start to its
    capture over ``legs``; ``staging_reach`` the leader nuke runs that reached
    their staging cell by detonation, over ``staging_runs``."""

    runs_per_support: dict[str, tuple[float, ...]] = field(default_factory=dict)
    taken_per_run: Measure = Measure(0.0, 0.0)
    runs: int = 0
    nukes_followed: Measure = Measure(0.0, 0.0)
    nukes_followed_pooled: Measure = Measure(0.0, 0.0)
    nuke_rounds: int = 0
    nukes: int = 0
    near_nuke_captures: dict[str, Measure] = field(default_factory=dict)
    support_captures: dict[str, int] = field(default_factory=dict)
    endings: dict[str, Measure] = field(default_factory=dict)
    downs_by_phase: dict[str, Measure] = field(default_factory=dict)
    draws: dict[str, dict[str, int]] = field(default_factory=dict)
    resupplies_near_nuke: tuple[float, ...] = ()
    leg_ticks: Measure = Measure(0.0, 0.0)
    leg_median: float | None = None
    legs: int = 0
    staging_reach: Measure = Measure(0.0, 0.0)
    staging_runs: int = 0


# MECH-18: ticks from a re-sighting to the first Shot that still count as "at once".
SIGHTING_WINDOWS = (0, 1, 4)


@dataclass(frozen=True)
class SightMeasures:
    """MOVE-10 and MECH-18, both teams. A *watched* tick is one a Downed player
    spends Taggable with an Active enemy seeing its cell; it is *walking* when the
    player heads for another cell and *moved* when its cell changed (a slow player
    moves on about half its walking ticks). ``reset_tags`` is the times tagged in
    the Reset window per round. A *re-sighting* is an enemy a player remembers
    coming back into its sight, the player able to shoot and the enemy Taggable;
    ``shot_within`` is the share of them the player shot at within that many ticks
    (``SIGHTING_WINDOWS``), before it lost sight. Shares are % with a
    cluster-robust error over the rounds."""

    watched_ticks: Measure = Measure(0.0, 0.0)
    walking: Measure = Measure(0.0, 0.0)
    moved: Measure = Measure(0.0, 0.0)
    reset_tags: Measure = Measure(0.0, 0.0)
    squares_per_down: Measure = Measure(0.0, 0.0)
    resightings: Measure = Measure(0.0, 0.0)
    shot_within: dict[int, Measure] = field(default_factory=dict)
    median_delay: float | None = None


@dataclass(frozen=True)
class ProbeResult:
    """``roles`` pools every seed; ``by_seed`` holds the same measures per seed.

    ``who_tags_whom`` and ``who_downs_whom`` are per round, both teams: attacker
    role to defender role to the Tags (Downs) landed.
    """

    roles: dict[str, RoleMeasures]
    sharing_by_seed: dict[int, float]
    by_seed: dict[int, dict[str, RoleMeasures]]
    team_captures_by_seed: dict[int, dict[str, int]]
    who_tags_whom: dict[str, dict[str, float]] = field(default_factory=dict)
    who_downs_whom: dict[str, dict[str, float]] = field(default_factory=dict)
    # CAL-03a: Tags made per round, both teams (se over the rounds), and doubles
    # as a % of every Resupply episode received, all roles pooled.
    round_tags: Measure = Measure(0.0, 0.0)
    doubles_share: Measure = Measure(0.0, 0.0)
    locks: LockMeasures = field(default_factory=LockMeasures)
    flips: FlipMeasures = field(default_factory=FlipMeasures)
    base_runs: BaseRunMeasures = field(default_factory=BaseRunMeasures)
    sight: SightMeasures = field(default_factory=SightMeasures)


@dataclass
class _EngineVisit:
    """CAL-04a: one engine visit as the observers saw it. ``causes`` and ``apart``
    are read at arrival (``apart`` None unless both supports are living and
    placed); ``ready_later`` is both ready on an ``at`` tick after arrival;
    ``reason`` is what ``end_visit`` was passed (None while open)."""

    critical: bool
    started: int
    arrived: int | None = None
    causes: tuple[str, ...] = ()
    apart: bool | None = None
    ready_later: bool = False
    reason: str | None = None


@dataclass
class _PlayerRound:
    """One player's numbers from one round, read off its counters and the observers."""

    times_tagged: int = 0
    shots_fired: int = 0
    downs_given: int = 0
    downs_taken: int = 0
    ticks_active: int = 0
    tags_made: int = 0
    reaction_shots: int = 0
    follow_up_shots: int = 0
    active_rolls: int = 0
    enemies_on_floor: int = 0
    # CAL-03a: the Elimination tick (None survived), the ticks in play, lives lost
    # to missiles and nukes, enemy Tags made and taken, enemy Tag Downs taken and
    # how many of them this player shot first, and each Resupply received as
    # (tick, "lives" | "shots") in arrival order.
    eliminated_at: int | None = None
    in_play_ticks: int = 0
    lives_missile: int = 0
    lives_nuke: int = 0
    enemy_tags_made: int = 0
    enemy_times_tagged: int = 0
    enemy_downs_taken: int = 0
    shot_first: int = 0
    resupplies: list[tuple[int, str]] = field(default_factory=list)
    # CAL-04a: the engine visits, lives lost per (cause, band) and, for an Ammo,
    # its Active plans per Chebyshev squares to its Medic.
    engine_visits: list[_EngineVisit] = field(default_factory=list)
    band_lives: Counter = field(default_factory=Counter)
    medic_distances: Counter = field(default_factory=Counter)

    def survived(self, minute: int) -> float:
        """100.0 unless Eliminated before ``minute``'s tick, else 0.0."""
        out_at = self.eliminated_at
        if out_at is not None and out_at < minute * TICKS_PER_MINUTE:
            return 0.0
        return 100.0

    @property
    def minutes_in_play(self) -> float:
        return self.in_play_ticks / TICKS_PER_MINUTE

    @property
    def life_resupplies(self) -> int:
        return sum(1 for _, kind in self.resupplies if kind == "lives")

    def visits(self) -> list[list[tuple[int, str]]]:
        """The Resupplies grouped into visits: no gap above ``VISIT_GAP_TICKS``."""
        groups: list[list[tuple[int, str]]] = []
        for resupply in self.resupplies:
            if groups and resupply[0] - groups[-1][-1][0] <= VISIT_GAP_TICKS:
                groups[-1].append(resupply)
            else:
                groups.append([resupply])
        return groups

    @property
    def active_share(self) -> float:
        return self.ticks_active / BatchSimulator.ROUND_TICKS

    @property
    def tags_per_active_minute(self) -> float:
        return _ratio(self.tags_made, self.ticks_active / TICKS_PER_MINUTE)

    @property
    def enemies_on_floor_per_active_roll(self) -> float:
        return _ratio(self.enemies_on_floor, self.active_rolls)


@dataclass
class _RoleTally:
    """One Role's raw counts, over one round or pooled over several."""

    modes: Counter = field(default_factory=Counter)
    sources: Counter = field(default_factory=Counter)
    squares: list[int] = field(default_factory=list)
    points: list[int] = field(default_factory=list)
    ticks_active: int = 0
    player_rounds: int = 0
    active_rolls: Counter = field(default_factory=Counter)
    empty_rolls: Counter = field(default_factory=Counter)
    still_ticks: int = 0
    hold_ticks: int = 0
    hold_runs: list[int] = field(default_factory=list)
    tag_plans: int = 0
    tags_made: int = 0
    resupply_plans: int = 0
    captures: int = 0
    elimination_ticks: list[int] = field(default_factory=list)
    rows: list[_PlayerRound] = field(default_factory=list)
    gaps: list[int] = field(default_factory=list)

    def add(self, other: _RoleTally) -> None:
        self.modes.update(other.modes)
        self.sources.update(other.sources)
        self.squares += other.squares
        self.points += other.points
        self.ticks_active += other.ticks_active
        self.player_rounds += other.player_rounds
        self.active_rolls.update(other.active_rolls)
        self.empty_rolls.update(other.empty_rolls)
        self.still_ticks += other.still_ticks
        self.hold_ticks += other.hold_ticks
        self.hold_runs += other.hold_runs
        self.tag_plans += other.tag_plans
        self.tags_made += other.tags_made
        self.resupply_plans += other.resupply_plans
        self.captures += other.captures
        self.elimination_ticks += other.elimination_ticks
        self.rows += other.rows
        self.gaps += other.gaps


@dataclass
class _LockTally:
    """MECH-24c: one round's Locks. ``locks`` counts ``(locker role, target
    state)``; ``ends`` counts ``(locker role, target state, LOCK_ENDS entry)``,
    the state read at the Lock start. The dodge counters are by the target's
    state at the plan or roll tick."""

    locks: Counter = field(default_factory=Counter)
    ends: Counter = field(default_factory=Counter)
    locked_plans: Counter = field(default_factory=Counter)
    dodge_plans: Counter = field(default_factory=Counter)
    rolls: Counter = field(default_factory=Counter)
    dodges: Counter = field(default_factory=Counter)


@dataclass
class _FlipTally:
    """MECH-25b: one round's Board flips. ``started`` counts the flips each
    Medic started (by ``tag_id``); ``ends`` counts ``FLIP_ENDINGS``;
    ``arrive_ticks`` holds start-to-arrival ticks of the flips that arrived."""

    started: Counter = field(default_factory=Counter)
    ends: Counter = field(default_factory=Counter)
    arrive_ticks: list[int] = field(default_factory=list)

    def close(self, flip: Any, reason: str) -> None:
        """Count a started flip's ending (a pending one is not a flip)."""
        if flip is None or flip.started is None:
            return
        self.ends[reason] += 1
        if flip.arrived is not None:
            self.arrive_ticks.append(flip.arrived - flip.started)


@dataclass
class _RunRecord:
    """MECH-26c: one Base run as the observers saw it. ``leader``: a nuke run
    that plans the bases (not a pair's follower). ``ending`` is the
    ``BASE_RUN_ENDINGS`` entry, ``down_phase`` the ``DOWN_PHASES`` entry of a
    run a Down ended, ``staged`` whether a leader nuke run reached its
    staging cell (read at the end)."""

    trigger: str
    role: str
    leader: bool
    captures: int = 0
    ending: str | None = None
    down_phase: str | None = None
    staged: bool = False


@dataclass
class _BaseRunTally:
    """MECH-26c: one round's Base runs. ``nukes`` holds each detonated nuke as
    (team, fire tick, detonation tick); ``captures`` each support live capture
    as (team, role, tick); ``draws`` counts (``PAIR_DRAWS`` entry, outcome);
    ``resupplies`` each landed Resupply as (team, tick)."""

    records: list[_RunRecord] = field(default_factory=list)
    nukes: list[tuple[str, int, int]] = field(default_factory=list)
    captures: list[tuple[str, str, int]] = field(default_factory=list)
    draws: Counter = field(default_factory=Counter)
    resupplies: list[tuple[str, int]] = field(default_factory=list)
    leg_ticks: list[int] = field(default_factory=list)


@dataclass
class _SightTally:
    """MOVE-10 / MECH-18: one round's watched Downed ticks and re-sightings.
    ``delays`` holds the ticks from each answered re-sighting to its Shot."""

    watched: int = 0
    walking: int = 0
    moved: int = 0
    reset_tags: int = 0
    downed_squares: int = 0
    downs: int = 0
    resightings: int = 0
    delays: list[int] = field(default_factory=list)


def _down_phase(run: Any, tick: int) -> str:
    """The ``DOWN_PHASES`` entry of *run* at *tick*."""
    if run.trigger != "nuke":
        return run.trigger
    if run.returning_to is not None:
        return "return"
    if run.detonation is not None and tick < run.detonation:
        return "fuse"
    if run.detonation is not None and tick < run.detonation + NUKE_WINDOW_TICKS:
        return "window"
    return "outbound"


@dataclass
class _RoundTally:
    """Everything one round's observers saw: plain counts a worker can return.

    The matrices count ``(attacker role, defender role)`` over both teams.
    """

    seed: int
    roles: dict[str, _RoleTally]
    sharing: float
    team_captures: dict[str, int]
    tags_by_pair: Counter = field(default_factory=Counter)
    downs_by_pair: Counter = field(default_factory=Counter)
    tags: int = 0  # Tags made in the round, both teams
    locks: _LockTally = field(default_factory=_LockTally)
    flips: _FlipTally = field(default_factory=_FlipTally)
    base_runs: _BaseRunTally = field(default_factory=_BaseRunTally)
    sight: _SightTally = field(default_factory=_SightTally)


def goal_sharing_share(goals_by_team_tick: Mapping) -> float:
    """The share of team-ticks where 2+ teammates hold the same goal.

    ``goals_by_team_tick`` maps each team-tick to ``{tag_id: goal}``.
    """
    if not goals_by_team_tick:
        return 0.0
    shared = sum(
        1
        for goals in goals_by_team_tick.values()
        if any(count > 1 for count in Counter(goals.values()).values())
    )
    return shared / len(goals_by_team_tick)


def _default_roster(team: str) -> list[tuple[str, _PlayerData]]:
    """Six Players on the model's default stats, so a Role's numbers come from the
    Role and not from a generated roster."""
    stats = {name: Player._meta.get_field(name).default for name in _SIMULATION_STATS}
    return [
        (role, _PlayerData(f"{team}-{slot}", f"{team} {role} {slot}", stats))
        for slot, role in enumerate(_ROSTER_SLOTS)
    ]


def _goal_source(player, goal) -> str:
    committed = player._committed_goal
    if committed is None or goal != committed[0]:
        return "override"
    return "action" if committed[1] else "positioning"


def _squares_to_target(player, all_alive: list) -> int | None:
    """Manhattan squares to the nearest placed target, or None with none."""
    _, roles, enemy = _TARGETS[player.role]
    distances = [
        abs(other.cell_row - player.cell_row) + abs(other.cell_col - player.cell_col)
        for other in all_alive
        if other.role in roles
        and (other.team_color != player.team_color) == enemy
        and other.cell_row is not None
    ]
    return min(distances, default=None)


def _ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def _share(counter: Counter, keys: Iterable[str] | None = None) -> dict[str, float]:
    total = sum(counter.values())
    names = sorted(counter) if keys is None else keys
    return {name: _ratio(counter[name], total) for name in names}


def _measure(values: Sequence[float]) -> Measure:
    """The mean of ``values`` and its standard error (0.0 below two values)."""
    mean = _ratio(sum(values), len(values))
    se = stdev(values) / sqrt(len(values)) if len(values) > 1 else 0.0
    return Measure(mean=mean, se=se)


def _ratio_measure(pairs: Sequence[tuple[float, float]], scale: float = 1.0) -> Measure:
    """``sum(y) / sum(x)`` over ``(y, x)`` pairs with its cluster-robust standard
    error (each pair one cluster), times ``scale``; 0.0 with no ``x``."""
    whole = sum(x for _, x in pairs)
    if not whole:
        return Measure(mean=0.0, se=0.0)
    ratio = sum(y for y, _ in pairs) / whole
    n = len(pairs)
    if n < 2:
        return Measure(mean=ratio * scale, se=0.0)
    spread = sum((y - ratio * x) ** 2 for y, x in pairs) * n / (n - 1)
    return Measure(mean=ratio * scale, se=sqrt(spread) / whole * scale)


def _double_count(resupplies: Sequence[tuple[int, str]]) -> int:
    """Doubles among a receiver's Resupplies in arrival order: each one pairs with
    the first unpaired one of the other kind at most ``DOUBLE_PAIR_TICKS`` later."""
    used = [False] * len(resupplies)
    pairs = 0
    for i, (tick, kind) in enumerate(resupplies):
        if used[i]:
            continue
        for j in range(i + 1, len(resupplies)):
            if resupplies[j][0] - tick > DOUBLE_PAIR_TICKS:
                break
            if not used[j] and resupplies[j][1] != kind:
                used[i] = used[j] = True
                pairs += 1
                break
    return pairs


def _doubles_share(rows: Sequence[_PlayerRound]) -> Measure:
    """Doubles as a % of the Resupply episodes received (a double is one)."""
    pairs = []
    for row in rows:
        doubles = _double_count(row.resupplies)
        pairs.append((float(doubles), float(len(row.resupplies) - doubles)))
    return _ratio_measure(pairs, 100.0)


def _visit_measures(rows: Sequence[_PlayerRound]) -> VisitMeasures:
    per_round, sizes, doubles, gaps = [], [], [], []
    for row in rows:
        visits = row.visits()
        per_round.append(float(len(visits)))
        for visit in visits:
            sizes.append(float(len(visit)))
            doubles.append(float(_double_count(visit)))
        gaps += [
            (after[0][0] - before[-1][0]) * TICK_SECONDS
            for before, after in zip(visits, visits[1:])
        ]
    return VisitMeasures(
        per_round=_measure(per_round),
        resupplies_per_visit=_measure(sizes),
        doubles_per_visit=_measure(doubles),
        gap_seconds=_measure(gaps),
        median_gap_seconds=float(median(gaps)) if gaps else None,
    )


def _band(tick: float) -> str:
    """The ``LIFE_BANDS`` label of ``tick``."""
    return next(label for end, label in LIFE_BANDS if tick < end)


def _readiness(
    player: Any, all_alive: list, movement_ctx: Any, tick: float
) -> tuple[tuple[str, ...], bool | None]:
    """The ``NOT_READY_CAUSES`` of *player*'s supports at ``tick`` (none: both
    Active and seeing it) and whether they are more than ``LEASH_SQUARES`` apart
    (None unless both are living and placed). A support not Active is Downed or
    Eliminated. Reads the engine's own sight test; no RNG."""
    causes = []
    supports = []
    for role in support_survival.SUPPORT_ROLES:
        support = support_survival.own_teammate(player, role, all_alive)
        if support is None or not support.is_active_at(tick):
            causes.append(f"{role} not Active")
        elif not resupply_visit.sees(player, support, movement_ctx):
            causes.append(f"{role} unseen")
        if support is not None and support.cell_row is not None:
            supports.append((support.cell_row, support.cell_col))
    apart = None
    if len(supports) == 2:
        apart = resupply_visit.chebyshev(*supports) > support_survival.LEASH_SQUARES
    return tuple(causes), apart


def _engine_visit_measures(rows: Sequence[_PlayerRound]) -> EngineVisitMeasures:
    def share(among, test) -> Measure:
        pairs = []
        for row in rows:
            group = [visit for visit in row.engine_visits if among(visit)]
            pairs.append((float(sum(1 for v in group if test(v))), float(len(group))))
        return _ratio_measure(pairs, 100.0)

    def arrived(visit: _EngineVisit) -> bool:
        return visit.arrived is not None

    def not_ready(visit: _EngineVisit) -> bool:
        return visit.arrived is not None and bool(visit.causes)

    to_arrive = [
        visit.arrived - visit.started
        for row in rows
        for visit in row.engine_visits
        if visit.arrived is not None
    ]
    return EngineVisitMeasures(
        normal_starts=_measure(
            [float(sum(not v.critical for v in row.engine_visits)) for row in rows]
        ),
        critical_starts=_measure(
            [float(sum(v.critical for v in row.engine_visits)) for row in rows]
        ),
        end_share={
            reason: share(lambda v: True, lambda v, r=reason: v.reason == r)
            for reason in VISIT_ENDS
        },
        median_ticks_to_arrive=float(median(to_arrive)) if to_arrive else None,
        never_arrived=share(lambda v: True, lambda v: v.arrived is None),
        ready_at_arrival=share(arrived, lambda v: not v.causes),
        not_ready_causes={
            cause: share(not_ready, lambda v, c=cause: c in v.causes)
            for cause in NOT_READY_CAUSES
        },
        supports_apart=share(
            lambda v: arrived(v) and v.apart is not None, lambda v: v.apart
        ),
        ready_later=share(arrived, lambda v: v.ready_later),
    )


def _cadence(gaps: Sequence[int]) -> Cadence:
    """The median gap and the share of the gaps in each cadence bin."""
    bins: Counter = Counter()
    for gap in gaps:
        bins[next(label for bound, label in _CADENCE_BINS if gap <= bound)] += 1
    return Cadence(
        median=float(median(gaps)) if gaps else None,
        bin_share={label: _ratio(bins[label], len(gaps)) for _, label in _CADENCE_BINS},
        gaps=len(gaps),
    )


def _per_round_matrix(pairs: Counter, rounds: int) -> dict[str, dict[str, float]]:
    """``pairs`` counts over ``rounds`` as attacker role to defender role, per round."""
    return {
        attacker: {
            defender: _ratio(pairs[(attacker, defender)], rounds) for defender in _ROLES
        }
        for attacker in _ROLES
    }


def _measures(role: str, tally: _RoleTally) -> RoleMeasures:
    round_ticks = BatchSimulator.ROUND_TICKS
    active_rolls = sum(tally.active_rolls.values())
    rows = tally.rows

    def measure(name: str) -> Measure:
        return _measure([getattr(row, name) for row in rows])

    distances: Counter = Counter()
    for row in rows:
        distances.update(row.medic_distances)
    reach = support_survival.LEASH_SQUARES

    return RoleMeasures(
        mode_share=_share(tally.modes),
        goal_share=_share(tally.sources, _GOAL_SOURCES),
        not_active_share=1.0 - tally.ticks_active / (round_ticks * tally.player_rounds),
        target=_TARGETS[role][0],
        squares_to_target=_ratio(sum(tally.squares), len(tally.squares)),
        mean_points=sum(tally.points) / len(tally.points),
        action_share=_share(tally.active_rolls, _CHOICES),
        empty_roll_share={
            action: _ratio(tally.empty_rolls[action], tally.active_rolls[action])
            for action in _CHOICES
        },
        still_share=_ratio(tally.still_ticks, active_rolls),
        hold_share=_ratio(tally.hold_ticks, active_rolls),
        hold_run=_ratio(sum(tally.hold_runs), len(tally.hold_runs)),
        tags_per_round=tally.tag_plans / tally.player_rounds,
        tags_made_per_round=tally.tags_made / tally.player_rounds,
        resupplies_per_round=tally.resupply_plans / tally.player_rounds,
        captures_per_round=tally.captures / tally.player_rounds,
        eliminated_share=len(tally.elimination_ticks) / tally.player_rounds,
        elimination_tick=(
            sum(tally.elimination_ticks) / len(tally.elimination_ticks)
            if tally.elimination_ticks
            else None
        ),
        times_tagged=measure("times_tagged"),
        shots_fired=measure("shots_fired"),
        downs_given=measure("downs_given"),
        downs_taken=measure("downs_taken"),
        active_share=measure("active_share"),
        tags_per_active_minute=measure("tags_per_active_minute"),
        reaction_shots=measure("reaction_shots"),
        follow_up_shots=measure("follow_up_shots"),
        enemies_on_floor_per_active_roll=measure("enemies_on_floor_per_active_roll"),
        mode_round_share={
            mode: ticks / (round_ticks * tally.player_rounds)
            for mode, ticks in sorted(tally.modes.items())
        },
        cadence=_cadence(tally.gaps),
        survival={
            minute: _measure([row.survived(minute) for row in rows])
            for minute in SURVIVAL_MINUTES
        },
        minutes_in_play=measure("minutes_in_play"),
        tag_downs_per_minute_in_play=_measure(
            [row.downs_given / row.minutes_in_play for row in rows if row.in_play_ticks]
        ),
        lives_lost={
            "tag": measure("downs_taken"),
            "missile": measure("lives_missile"),
            "nuke": measure("lives_nuke"),
        },
        life_resupplies=measure("life_resupplies"),
        doubles_share=_doubles_share(rows),
        hit_ratio=_ratio_measure(
            [(row.enemy_tags_made, row.enemy_times_tagged) for row in rows]
        ),
        shot_first_share=_ratio_measure(
            [(row.shot_first, row.enemy_downs_taken) for row in rows], 100.0
        ),
        visits=_visit_measures(rows),
        engine_visits=_engine_visit_measures(rows),
        lives_by_band={
            cause: {
                label: _measure([float(row.band_lives[(cause, label)]) for row in rows])
                for _, label in LIFE_BANDS
            }
            for cause in LIFE_CAUSES
        },
        medic_distance_median=(
            float(median(distances.elements())) if distances else None
        ),
        medic_distance_far=_ratio_measure(
            [
                (
                    float(sum(n for d, n in row.medic_distances.items() if d > reach)),
                    float(sum(row.medic_distances.values())),
                )
                for row in rows
            ],
            100.0,
        ),
        medic_distance_plans=sum(distances.values()),
    )


def _role_measures(tallies: Mapping[str, _RoleTally]) -> dict[str, RoleMeasures]:
    """Measures for each Role with a finished player; a goal spy can see others."""
    return {
        role: _measures(role, tallies[role])
        for role in sorted(tallies)
        if tallies[role].player_rounds
    }


def _is_downed(player: Any, tick: float) -> bool:
    """In play and not Active after a Down (a Resupply's reset is not one)."""
    return (
        player.final_lives > 0
        and not player.is_active_at(tick)
        and getattr(player, "last_resupplied_at", None) != player.last_downed_time
    )


def _probe_round(task: tuple) -> _RoundTally:
    """Play one observed round: ``task`` is ``(red, blue, movement_ctx, seed)``.

    The observers are installed in this process for the round and put back after
    it, so a worker process observes its own rounds. They read and call through,
    never roll, so the round is the one the seed plays unobserved.
    """
    red, blue, movement_ctx, seed = task
    tallies: dict[str, _RoleTally] = defaultdict(_RoleTally)
    rows: dict[int, _PlayerRound] = defaultdict(_PlayerRound)
    last_shot_tick: dict[int, int] = {}
    tags_by_pair: Counter = Counter()
    downs_by_pair: Counter = Counter()
    open_runs: Counter = Counter()
    goals_by_team_tick: dict = {}
    team_captures = {"red": 0, "blue": 0}
    real_choose = entrypoints.choose_goal_cell
    real_plan = entrypoints.plan_action
    real_capture = entrypoints._capture_base_shared
    # The tick loop fires Shots through the name ``entrypoints`` imported; a Reaction
    # or Follow-up with no cooldown fires through the resolver's own module.
    real_resolve = entrypoints.resolve_shot
    real_shot_resolve = shot_module.resolve_shot
    # CAL-03a: the missile's lives and every Resupply received, read off the
    # class attributes the engine calls through.
    real_missile = BatchSimulator._complete_missile
    real_resupply_lives = EventLog.resupply_lives
    real_resupply_ammo = EventLog.resupply_ammo
    # The tick of the latest enemy Tag per (attacker, defender), for shot-first.
    last_enemy_tag: dict[tuple[int, int], int] = {}
    # CAL-04a: the engine's visits, read through the module attributes the engine
    # calls (``down.record_down`` and ``end_open_visits`` call ``end_visit`` so).
    real_nuke = BatchSimulator._complete_nuke
    real_visit_step = resupply_visit.visit_step
    real_end_visit = resupply_visit.end_visit
    open_visits: dict[int, _EngineVisit] = {}
    # MECH-23: the Advance that follows a hider's roll decides its Still tick.
    real_advance = BatchSimulator._advance_player
    hiding_at: dict[int, float] = {}
    # MECH-24c: the Lock start (the name ``BatchSimulator._start_missile_lock``
    # calls). Each live Lock's (locker role, target state) by the locker's id.
    real_lock_start = entrypoints._start_missile_lock_shared
    lock_tally = _LockTally()
    open_locks: dict[int, tuple[str, str]] = {}

    # MOVE-10 / MECH-18: the walk goal of each Advance, and per (player, enemy)
    # whether it was in sight after the last Advance and the tick of a re-sighting
    # not yet answered with a Shot.
    real_move = BatchSimulator._move_player_in_memory
    real_overwatch = BatchSimulator._collect_overwatch_attempts
    sight_tally = _SightTally()
    walks_to: dict[int, Any] = {}
    in_sight: set[tuple[int, int]] = set()
    unanswered: dict[tuple[int, int], int] = {}

    def observed_move(sim, player, second, goal_cell, *args, **kwargs):
        walks_to[id(player)] = goal_cell
        return real_move(sim, player, second, goal_cell, *args, **kwargs)

    def observe_downed_advance(player, all_alive, second, before) -> None:
        if movement_ctx is None or not _is_downed(player, second):
            return
        here = (player.cell_row, player.cell_col)
        if here != before:
            sight_tally.downed_squares += len(player._last_step_cells)
        watched = player.is_taggable_at(second) and any(
            enemy.team_color != player.team_color
            and enemy.is_active_at(second)
            and movement_ctx.can_see((enemy.cell_row, enemy.cell_col), before)
            for enemy in all_alive
        )
        if watched:
            goal = walks_to.get(id(player))
            sight_tally.watched += 1
            sight_tally.walking += goal is not None and goal != before
            sight_tally.moved += here != before

    def observed_overwatch(sim, all_alive, second, ctx):
        # Every Advance of the tick is done and none of its Shots is fired.
        for player in all_alive if ctx is not None else ():
            seen_cells = ctx.sight_data.get(f"{player.cell_row},{player.cell_col}", ())
            for enemy in all_alive:
                if enemy.team_color == player.team_color:
                    continue
                pair = (id(player), id(enemy))
                if f"{enemy.cell_row},{enemy.cell_col}" not in seen_cells:
                    in_sight.discard(pair)
                    unanswered.pop(pair, None)
                    continue
                if pair in in_sight:
                    continue
                in_sight.add(pair)
                entry = player.player_memory.get(enemy.tag_id)
                stale = support_survival.stale_table("ticks")[enemy.role]
                if (
                    entry is not None
                    and second - entry["timestamp"] <= stale
                    and player.is_active_at(second)
                    and player.final_shots > 0
                    and enemy.is_taggable_at(second)
                ):
                    sight_tally.resightings += 1
                    unanswered[pair] = second
        return real_overwatch(sim, all_alive, second, ctx)

    def target_state(player, tick) -> str:
        return "active" if player.is_active_at(tick) else "reset"

    def observed_lock_start(attacker, defender, second, *args, **kwargs):
        lock = real_lock_start(attacker, defender, second, *args, **kwargs)
        if lock is not None:
            state = target_state(defender, second)
            open_locks[id(attacker)] = (attacker.role, state)
            lock_tally.locks[(attacker.role, state)] += 1
        return lock

    def end_lock(locker, end: str) -> None:
        held = open_locks.pop(id(locker), None)
        if held is not None:
            lock_tally.ends[(*held, end)] += 1

    # The cancel: every ``cancel_missile_lock``, from whichever module calls it,
    # writes its row through this one ``EventLog`` verb.
    real_lock_cancelled = EventLog.lock_cancelled

    def observed_lock_cancelled(log, locker, defender, tick, *, reason):
        real_lock_cancelled(log, locker, defender, tick, reason=reason)
        end_lock(locker, reason)

    # MECH-25b: the Board flips. A start writes the ``board_flip`` row; every
    # ending goes through ``board_flip.end_flip`` (module-global lookups, so
    # ``tick_flip`` and ``end_on_down`` reach the observer too).
    real_board_flip = EventLog.board_flip
    real_end_flip = board_flip.end_flip
    flip_tally = _FlipTally()

    def observed_board_flip(log, medic, tick, target):
        real_board_flip(log, medic, tick, target)
        flip_tally.started[medic.tag_id] += 1

    def observed_end_flip(player, tick, reason):
        flip_tally.close(player.flip, reason)
        real_end_flip(player, tick, reason)

    # MECH-26c: the Base runs. A start writes the ``base_run`` row (the run is
    # on the player by then); every ending goes through ``base_run.end_base_run``
    # and every pair draw through ``base_run._pair_draw`` (module-global
    # lookups); the tick loop fires a nuke through the name ``entrypoints``
    # imported. Each live run's record and run object by the player's id.
    real_base_run_row = EventLog.base_run
    real_end_base_run = base_run.end_base_run
    real_pair_draw = base_run._pair_draw
    real_nuke_fire = entrypoints.start_on_nuke_fire
    run_tally = _BaseRunTally()
    live_runs: dict[int, tuple[_RunRecord, Any]] = {}
    drawn_runs: dict[int, Any] = {}  # holds each run, so its id stays its own
    fired: dict[tuple[int, int], int] = {}

    def observed_base_run_row(
        log: EventLog,
        player: Any,
        tick: int,
        phase: Literal["start", "end"],
        trigger: str,
        bases: list[str],
        reason: str | None = None,
        taken: list[str] | None = None,
    ) -> None:
        real_base_run_row(log, player, tick, phase, trigger, bases, reason, taken)
        run = getattr(player, "base_run", None)
        if phase == "start" and run is not None:
            leader = trigger == "nuke" and run.lead is None
            record = _RunRecord(trigger, player.role, leader)
            run_tally.records.append(record)
            live_runs[id(player)] = (record, run)

    def close_base_run(player, tick: int, reason: str) -> None:
        held = live_runs.pop(id(player), None)
        if held is None:
            return
        record, run = held
        record.ending = reason
        record.staged = run.staged_at is not None
        if reason in ("down", "eliminated"):
            record.down_phase = _down_phase(run, tick)

    def observed_end_base_run(player, tick, reason):
        real_end_base_run(player, tick, reason)  # raises on an unknown reason
        close_base_run(player, tick, reason)

    def observed_pair_draw(medic, ammo, tick, rctx):
        outcome = real_pair_draw(medic, ammo, tick, rctx)
        run = medic.base_run
        kind = "return" if id(run) in drawn_runs else "pre"
        drawn_runs[id(run)] = run
        run_tally.draws[(kind, outcome)] += 1
        return outcome

    def observed_nuke_fire(nuker, teammates, tick, detonation, ctx):
        fired[(id(nuker), int(detonation))] = int(tick)
        return real_nuke_fire(nuker, teammates, tick, detonation, ctx)

    # The dodge rolls: the name the tick loop's ``dodge`` dispatch calls.
    real_resolve_dodge = entrypoints.resolve_dodge

    def observed_resolve_dodge(dodger, ctx, tick):
        state = target_state(dodger, tick)
        results = real_resolve_dodge(dodger, ctx, tick)
        lock_tally.rolls[state] += len(results)
        lock_tally.dodges[state] += sum(results)
        return results

    def observed_visit_step(player, all_alive, movement_ctx, tick):
        critical = resupply_visit.is_critical(player)
        before = player.visit
        action = real_visit_step(player, all_alive, movement_ctx, tick)
        after = player.visit
        if before is None and after is not None:
            open_visits[id(player)] = _EngineVisit(critical, int(tick))
            rows[id(player)].engine_visits.append(open_visits[id(player)])
        record = open_visits.get(id(player))
        if record is None or after is None or after.arrived is None:
            return action
        if record.arrived is None:
            record.arrived = int(after.arrived)
            record.causes, record.apart = _readiness(
                player, all_alive, movement_ctx, tick
            )
        elif after.phase == "at" and not record.ready_later:
            causes, _ = _readiness(player, all_alive, movement_ctx, tick)
            record.ready_later = not causes
        return action

    def observed_end_visit(player, tick, reason):
        record = open_visits.pop(id(player), None)
        if record is not None:
            record.reason = reason
        return real_end_visit(player, tick, reason)

    def observed_nuke(sim, player, second, opposing_players, ctx=None):
        # MECH-26c: a nuke detonates on the engine's own condition.
        if player.is_active_at(second) and player.final_lives > 0:
            fire = fired.get((id(player), int(second)), int(second))
            run_tally.nukes.append((player.team_color, fire, int(second)))
        before = {id(p): p.counters.lives_lost_to_nukes for p in opposing_players}
        outcome = real_nuke(sim, player, second, opposing_players, ctx)
        for opp in opposing_players:
            lost = opp.counters.lives_lost_to_nukes - before[id(opp)]
            if lost:
                rows[id(opp)].band_lives[("nuke", _band(second))] += lost
        return outcome

    def observe_enemy_tag(attacker, defender, tick: int, downed: bool) -> None:
        rows[id(attacker)].enemy_tags_made += 1
        rows[id(defender)].enemy_times_tagged += 1
        if downed:
            rows[id(defender)].enemy_downs_taken += 1
            back = last_enemy_tag.get((id(defender), id(attacker)))
            if back is not None and tick - back <= SHOT_FIRST_TICKS:
                rows[id(defender)].shot_first += 1
        last_enemy_tag[(id(attacker), id(defender))] = tick

    def observed_missile(sim, attacker, defender, second, ctx=None):
        # The tick loop takes the Lock out of ``ctx.missile_locks`` just before.
        end_lock(attacker, "missile")
        lives = defender.final_lives
        real_missile(sim, attacker, defender, second, ctx)
        lost = lives - defender.final_lives
        rows[id(defender)].lives_missile += lost
        if lost:
            rows[id(defender)].band_lives[("missile", _band(second))] += lost

    def observed_resupply(real, kind: str):
        def observe(log, supporter, requestor, tick, *, amount=None):
            rows[id(requestor)].resupplies.append((int(tick), kind))
            run_tally.resupplies.append((supporter.team_color, int(tick)))
            return real(log, supporter, requestor, tick, amount=amount)

        return observe

    def observed_resolve(real):
        def observe(attacker, defender, tick, *, kind, ctx, chain_depth=0):
            tags_before = attacker.counters.tags_made
            misses_before = attacker.counters.shots_missed
            outcome = real(
                attacker, defender, tick, kind=kind, ctx=ctx, chain_depth=chain_depth
            )
            hit = attacker.counters.tags_made > tags_before
            missed = attacker.counters.shots_missed > misses_before
            if hit or missed:
                sighted = unanswered.pop((id(attacker), id(defender)), None)
                if sighted is not None:
                    sight_tally.delays.append(tick - sighted)
                last = last_shot_tick.get(id(attacker))
                if last is not None:
                    tallies[attacker.role].gaps.append(tick - last)
                last_shot_tick[id(attacker)] = tick
            if hit:
                tags_by_pair[(attacker.role, defender.role)] += 1
                if outcome.downed:
                    downs_by_pair[(attacker.role, defender.role)] += 1
                    rows[id(attacker)].downs_given += 1
                    rows[id(defender)].downs_taken += 1
                    rows[id(defender)].band_lives[("tag", _band(tick))] += 1
                if attacker.team_color != defender.team_color:
                    observe_enemy_tag(attacker, defender, tick, outcome.downed)
            return outcome

        return observe

    def observed_capture(player, *args, **kwargs) -> bool:
        # Only a live capture comes through here; the round-end award does not.
        run = getattr(player, "base_run", None)
        captured = real_capture(player, *args, **kwargs)
        if captured:
            tallies[player.role].captures += 1
            team_captures[player.team_color] += 1
            # MECH-26c: (player, base_id, second, ...), the engine's order.
            tick = int(args[1] if len(args) > 1 else kwargs.get("second", 0))
            if player.role in support_survival.SUPPORT_ROLES:
                run_tally.captures.append((player.team_color, player.role, tick))
            held = live_runs.get(id(player))
            if held is not None:
                held[0].captures += 1
                if run is not None and run.bases and tick >= run.leg_started:
                    run_tally.leg_ticks.append(tick - run.leg_started)
        return captured

    def observed_advance(sim, player, all_alive, second, *args, **kwargs):
        # MECH-23 Still %: a hider marked at this tick's roll is still when its
        # Advance leaves it on its cell.
        hider = hiding_at.pop(id(player), None) == second
        before = (player.cell_row, player.cell_col)
        walks_to.pop(id(player), None)
        outcome = real_advance(sim, player, all_alive, second, *args, **kwargs)
        observe_downed_advance(player, all_alive, second, before)
        if hider and (player.cell_row, player.cell_col) == before:
            tallies[player.role].still_ticks += 1
        return outcome

    def close_run(player) -> None:
        length = open_runs.pop(id(player), 0)
        if length:
            tallies[player.role].hold_runs.append(length)

    def observed_plan(
        player,
        all_alive,
        second,
        movement_ctx=None,
        *,
        save_player=None,
        time_domain="seconds",
        lockers=(),
    ):
        plans = real_plan(
            player,
            all_alive,
            second,
            movement_ctx,
            save_player=save_player,
            time_domain=time_domain,
            lockers=lockers,  # MECH-24: the Locks on the player
        )
        tally = tallies[player.role]
        if lockers:  # MECH-24c: a locked plan, and whether it dodges
            state = target_state(player, second)
            lock_tally.locked_plans[state] += 1
            if any(plan["type"] == "dodge" for plan in plans):
                lock_tally.dodge_plans[state] += 1
        for plan in plans:
            if plan["type"] == "tag":
                tally.tag_plans += 1
            elif plan["type"] in _RESUPPLY_PLANS:
                tally.resupply_plans += 1
        active = player.is_active_at(second)
        if active:
            tally.active_rolls[player.last_chosen_action] += 1
            row = rows[id(player)]
            row.active_rolls += 1
            row.enemies_on_floor += sum(
                1
                for other in all_alive
                if other.team_color != player.team_color and other.final_lives > 0
            )
            if player.role == "ammo" and player.cell_row is not None:
                medic = support_survival.own_teammate(player, "medic", all_alive)
                if medic is not None and medic.cell_row is not None:
                    row.medic_distances[
                        resupply_visit.chebyshev(
                            (player.cell_row, player.cell_col),
                            (medic.cell_row, medic.cell_col),
                        )
                    ] += 1
            if not plans:
                tally.empty_rolls[player.last_chosen_action] += 1
            if player.is_holding or player.last_chosen_action == "capture_base":
                tally.still_ticks += 1
            elif player.is_hiding or player.last_chosen_action == "hide":
                if movement_ctx is None:
                    tally.still_ticks += 1  # no map, no Advance: the hider stays
                else:
                    hiding_at[id(player)] = second  # still unless the Advance moves
        if not player.is_holding:
            close_run(player)
        elif active:
            tally.hold_ticks += 1
            open_runs[id(player)] += 1
        return plans

    def observed_choose(
        player,
        all_alive,
        spawn_cells,
        movement_ctx=None,
        intended_action="",
        second=0.0,
        time_domain="seconds",
    ):
        goal = real_choose(
            player,
            all_alive,
            spawn_cells,
            movement_ctx,
            intended_action,
            second,
            time_domain,
        )
        if goal is not None:
            key = (second, player.team_color)
            goals_by_team_tick.setdefault(key, {})[player.tag_id] = goal
        tallies[player.role].sources[_goal_source(player, goal)] += 1
        if player.cell_row is not None:
            distance = _squares_to_target(player, all_alive)
            if distance is not None:
                tallies[player.role].squares.append(distance)
        return goal

    entrypoints.choose_goal_cell = observed_choose
    entrypoints.plan_action = observed_plan
    entrypoints._start_missile_lock_shared = observed_lock_start
    entrypoints.resolve_dodge = observed_resolve_dodge
    entrypoints._capture_base_shared = observed_capture
    entrypoints.resolve_shot = observed_resolve(real_resolve)
    shot_module.resolve_shot = observed_resolve(real_shot_resolve)
    BatchSimulator._complete_missile = observed_missile  # type: ignore[method-assign]
    BatchSimulator._complete_nuke = observed_nuke  # type: ignore[method-assign]
    BatchSimulator._advance_player = observed_advance  # type: ignore[method-assign, assignment]
    BatchSimulator._move_player_in_memory = observed_move  # type: ignore[method-assign, assignment]
    BatchSimulator._collect_overwatch_attempts = observed_overwatch  # type: ignore[method-assign]
    resupply_visit.visit_step = observed_visit_step
    resupply_visit.end_visit = observed_end_visit
    EventLog.resupply_lives = observed_resupply(  # type: ignore[method-assign]
        real_resupply_lives, "lives"
    )
    EventLog.resupply_ammo = observed_resupply(  # type: ignore[method-assign]
        real_resupply_ammo, "shots"
    )
    EventLog.lock_cancelled = observed_lock_cancelled  # type: ignore[method-assign]
    EventLog.board_flip = observed_board_flip  # type: ignore[method-assign]
    board_flip.end_flip = observed_end_flip
    EventLog.base_run = observed_base_run_row  # type: ignore[method-assign, assignment]
    base_run.end_base_run = observed_end_base_run
    base_run._pair_draw = observed_pair_draw
    entrypoints.start_on_nuke_fire = observed_nuke_fire
    try:
        random.seed(seed)
        result, reds, blues = BatchSimulator()._simulate_round(
            list(red), list(blue), movement_ctx=movement_ctx
        )
        # Minutes in play stop at a team wipe (decision 3): the engine credits a
        # survivor the rest of the round as Active, the probe does not.
        round_end = min(
            result.get("eliminated_at", SURVIVED_SENTINEL), BatchSimulator.ROUND_TICKS
        )
        round_tags = 0
        for player in reds + blues:
            close_run(player)
            tally = tallies[player.role]
            counters = player.counters
            tally.modes.update({str(mode): n for mode, n in player.mode_ticks.items()})
            tally.points.append(counters.points_scored)
            tally.tags_made += counters.tags_made
            tally.ticks_active += player.ticks_active
            tally.player_rounds += 1
            if player.was_eliminated_at < SURVIVED_SENTINEL:
                tally.elimination_ticks.append(player.was_eliminated_at)
            row = rows[id(player)]
            row.times_tagged = counters.times_tagged
            row.tags_made = counters.tags_made
            row.shots_fired = counters.tags_made + counters.shots_missed
            row.reaction_shots = counters.reaction_shots
            row.follow_up_shots = counters.follow_up_shots
            row.ticks_active = player.ticks_active
            eliminated = player.was_eliminated_at < SURVIVED_SENTINEL
            row.eliminated_at = player.was_eliminated_at if eliminated else None
            row.in_play_ticks = min(player.was_eliminated_at, round_end)
            row.lives_nuke = counters.lives_lost_to_nukes
            round_tags += counters.tags_made
            sight_tally.reset_tags += counters.times_tagged_in_reset_window
            sight_tally.downs += getattr(player, "downs_taken", 0)
            tally.rows.append(row)
            # A scripted test player has no ``flip``.
            flip_tally.close(getattr(player, "flip", None), "round_end")
            close_base_run(player, round_end, "round_end")
    finally:
        entrypoints.choose_goal_cell = real_choose
        entrypoints.plan_action = real_plan
        entrypoints._start_missile_lock_shared = real_lock_start
        entrypoints.resolve_dodge = real_resolve_dodge
        entrypoints._capture_base_shared = real_capture
        entrypoints.resolve_shot = real_resolve
        shot_module.resolve_shot = real_shot_resolve
        BatchSimulator._complete_missile = real_missile  # type: ignore[method-assign]
        BatchSimulator._complete_nuke = real_nuke  # type: ignore[method-assign]
        BatchSimulator._advance_player = real_advance  # type: ignore[method-assign]
        BatchSimulator._move_player_in_memory = real_move  # type: ignore[method-assign]
        BatchSimulator._collect_overwatch_attempts = real_overwatch  # type: ignore[method-assign]
        resupply_visit.visit_step = real_visit_step
        resupply_visit.end_visit = real_end_visit
        EventLog.resupply_lives = real_resupply_lives  # type: ignore[method-assign]
        EventLog.resupply_ammo = real_resupply_ammo  # type: ignore[method-assign]
        EventLog.lock_cancelled = real_lock_cancelled  # type: ignore[method-assign]
        EventLog.board_flip = real_board_flip  # type: ignore[method-assign]
        board_flip.end_flip = real_end_flip
        EventLog.base_run = real_base_run_row  # type: ignore[method-assign]
        base_run.end_base_run = real_end_base_run
        base_run._pair_draw = real_pair_draw
        entrypoints.start_on_nuke_fire = real_nuke_fire
    return _RoundTally(
        seed=seed,
        roles=dict(tallies),
        sharing=goal_sharing_share(goals_by_team_tick),
        team_captures=team_captures,
        tags_by_pair=tags_by_pair,
        downs_by_pair=downs_by_pair,
        tags=round_tags,
        locks=lock_tally,
        flips=flip_tally,
        base_runs=run_tally,
        sight=sight_tally,
    )


def _sight_measures(rounds: Sequence[_RoundTally]) -> SightMeasures:
    """MOVE-10 / MECH-18: the ``SightMeasures`` of the rounds, in their order."""
    tallies = [played.sight for played in rounds]
    delays = [delay for tally in tallies for delay in tally.delays]
    return SightMeasures(
        watched_ticks=_measure([float(t.watched) for t in tallies]),
        walking=_ratio_measure([(t.walking, t.watched) for t in tallies], 100.0),
        moved=_ratio_measure([(t.moved, t.watched) for t in tallies], 100.0),
        reset_tags=_measure([float(t.reset_tags) for t in tallies]),
        squares_per_down=_ratio_measure([(t.downed_squares, t.downs) for t in tallies]),
        resightings=_measure([float(t.resightings) for t in tallies]),
        shot_within={
            window: _ratio_measure(
                [
                    (sum(delay <= window for delay in t.delays), t.resightings)
                    for t in tallies
                ],
                100.0,
            )
            for window in SIGHTING_WINDOWS
        },
        median_delay=median(delays) if delays else None,
    )


def _base_run_measures(rounds: Sequence[_RoundTally]) -> BaseRunMeasures:
    """MECH-26c: the ``BaseRunMeasures`` of the rounds, in their order."""

    def players(played: _RoundTally, role: str) -> int:
        tally = played.roles.get(role)
        return tally.player_rounds if tally is not None else 0

    def share(read) -> Measure:
        return _ratio_measure([read(played.base_runs) for played in rounds], 100.0)

    def followed(tally: _BaseRunTally, team: str, det: int) -> bool:
        return any(
            side == team and 0 <= tick - det <= NUKE_FOLLOW_TICKS
            for side, _, tick in tally.captures
        )

    def near(tally: _BaseRunTally, team: str, tick: int) -> bool:
        return any(
            side == team and 0 <= tick - det <= NUKE_NEAR_TICKS
            for side, _, det in tally.nukes
        )

    def follow_pair(tally: _BaseRunTally) -> tuple[float, float]:
        hits = sum(followed(tally, team, det) for team, _, det in tally.nukes)
        return float(hits), float(len(tally.nukes))

    def near_pair(tally: _BaseRunTally, role: str) -> tuple[float, float]:
        mine = [(team, tick) for team, r, tick in tally.captures if r == role]
        return float(sum(near(tally, t, tick) for t, tick in mine)), float(len(mine))

    def resupplies(tally: _BaseRunTally) -> float:
        landed = sum(
            any(
                side == team and fire <= tick <= det + NUKE_RESUPPLY_AFTER_TICKS
                for side, fire, det in tally.nukes
            )
            for team, tick in tally.resupplies
        )
        return landed / 2  # per team

    def runs_of(tally: _BaseRunTally, trigger: str) -> float:
        return float(sum(r.trigger == trigger for r in tally.records))

    def phase_pair(tally: _BaseRunTally, phase: str) -> tuple[float, float]:
        trigger = phase if phase in ("streak", "own") else "nuke"
        downs = sum(r.down_phase == phase for r in tally.records)
        return float(downs), runs_of(tally, trigger)

    records = [r for played in rounds for r in played.base_runs.records]
    legs = [float(t) for played in rounds for t in played.base_runs.leg_ticks]
    with_nukes = [played.base_runs for played in rounds if played.base_runs.nukes]
    leaders = [r for r in records if r.leader]
    return BaseRunMeasures(
        runs_per_support={
            f"{trigger} {role}": tuple(
                _ratio(
                    sum(
                        r.trigger == trigger and r.role == role
                        for r in played.base_runs.records
                    ),
                    players(played, role),
                )
                for played in rounds
            )
            for trigger, role in RUN_KINDS
        },
        taken_per_run=_measure([float(r.captures) for r in records]),
        runs=len(records),
        nukes_followed=_measure(
            [100.0 * hits / nukes for hits, nukes in map(follow_pair, with_nukes)]
        ),
        nukes_followed_pooled=share(follow_pair),
        nuke_rounds=len(with_nukes),
        nukes=sum(len(played.base_runs.nukes) for played in rounds),
        near_nuke_captures={
            role: share(lambda t, r=role: near_pair(t, r))
            for role in support_survival.SUPPORT_ROLES
        },
        support_captures={
            role: sum(
                r == role for played in rounds for _, r, _ in played.base_runs.captures
            )
            for role in support_survival.SUPPORT_ROLES
        },
        endings={
            end: share(
                lambda t, e=end: (
                    float(sum(r.ending == e for r in t.records)),
                    float(len(t.records)),
                )
            )
            for end in BASE_RUN_ENDINGS
        },
        downs_by_phase={
            phase: share(lambda t, p=phase: phase_pair(t, p)) for phase in DOWN_PHASES
        },
        draws={
            kind: {
                outcome: sum(
                    played.base_runs.draws[(kind, outcome)] for played in rounds
                )
                for outcome in PAIR_DRAW_OUTCOMES
            }
            for kind in PAIR_DRAWS
        },
        resupplies_near_nuke=tuple(resupplies(played.base_runs) for played in rounds),
        leg_ticks=_measure(legs),
        leg_median=float(median(legs)) if legs else None,
        legs=len(legs),
        staging_reach=share(
            lambda t: (
                float(sum(r.leader and r.staged for r in t.records)),
                float(sum(r.leader for r in t.records)),
            )
        ),
        staging_runs=len(leaders),
    )


def _flip_measures(rounds: Sequence[_RoundTally]) -> FlipMeasures:
    """MECH-25b: the ``FlipMeasures`` of the rounds, in their order."""

    def medics(played: _RoundTally) -> int:
        tally = played.roles.get("medic")
        return tally.player_rounds if tally is not None else 0

    def started(played: _RoundTally) -> int:
        return sum(played.flips.started.values())

    arrive = [float(t) for played in rounds for t in played.flips.arrive_ticks]
    return FlipMeasures(
        per_medic=tuple(_ratio(started(played), medics(played)) for played in rounds),
        most_per_medic=max(
            (n for played in rounds for n in played.flips.started.values()),
            default=0,
        ),
        endings={
            end: _ratio_measure(
                [(played.flips.ends[end], started(played)) for played in rounds],
                100.0,
            )
            for end in FLIP_ENDINGS
        },
        arrive_ticks=_measure(arrive),
        arrivals=len(arrive),
    )


def _lock_measures(rounds: Sequence[_RoundTally]) -> LockMeasures:
    """MECH-24c: the ``LockMeasures`` of the rounds, in their order."""

    def per_round(read) -> dict[str, tuple[float, ...]]:
        return {
            role: tuple(float(read(played, role)) for played in rounds)
            for role in LOCKER_ROLES
        }

    def locks(played: _RoundTally, role: str) -> int:
        return sum(played.locks.locks[(role, state)] for state in TARGET_STATES)

    def missiles(played: _RoundTally, role: str) -> int:
        return sum(
            played.locks.ends[(role, state, "missile")] for state in TARGET_STATES
        )

    def players(played: _RoundTally, role: str) -> int:
        tally = played.roles.get(role)
        return tally.player_rounds if tally is not None else 0

    def in_scope(counter: Counter, scope: str, *tail: str) -> float:
        """``counter``'s count over every locker role, for one target state
        (``scope``) or both (``all``), ending in ``tail``."""
        states = TARGET_STATES if scope == "all" else (scope,)
        return float(
            sum(
                counter[(role, state, *tail)]
                for role in LOCKER_ROLES
                for state in states
            )
        )

    def share(read) -> Measure:
        return _ratio_measure([read(played.locks) for played in rounds], 100.0)

    def ended(tally: _LockTally, scope: str, outcome: str) -> float:
        if outcome != "open":
            return in_scope(tally.ends, scope, outcome)
        closed = sum(in_scope(tally.ends, scope, end) for end in LOCK_ENDS)
        return in_scope(tally.locks, scope) - closed

    scopes = ("all", *TARGET_STATES)

    return LockMeasures(
        locks=per_round(locks),
        missiles=per_round(missiles),
        missiles_per_player=per_round(
            lambda played, role: _ratio(missiles(played, role), players(played, role))
        ),
        all_locks=tuple(float(sum(played.locks.locks.values())) for played in rounds),
        conversion={
            scope: share(
                lambda t, s=scope: (
                    in_scope(t.ends, s, "missile"),
                    in_scope(t.locks, s),
                )
            )
            for scope in scopes
        },
        state_share={
            state: share(
                lambda t, s=state: (in_scope(t.locks, s), in_scope(t.locks, "all"))
            )
            for state in TARGET_STATES
        },
        endings={
            scope: {
                outcome: share(
                    lambda t, s=scope, o=outcome: (
                        ended(t, s, o),
                        in_scope(t.locks, s),
                    )
                )
                for outcome in LOCK_OUTCOMES
            }
            for scope in scopes
        },
        dodge_pick={
            state: share(lambda t, s=state: (t.dodge_plans[s], t.locked_plans[s]))
            for state in TARGET_STATES
        },
        dodge_success={
            state: share(lambda t, s=state: (t.dodges[s], t.rolls[s]))
            for state in TARGET_STATES
        },
        locked_plans={
            state: sum(played.locks.locked_plans[state] for played in rounds)
            for state in TARGET_STATES
        },
        dodge_rolls={
            state: sum(played.locks.rolls[state] for played in rounds)
            for state in TARGET_STATES
        },
    )


def probe_seeds(seed: int, count: int) -> list[int]:
    """``count`` per-round seeds drawn from ``random.Random(seed)``, in round order."""
    generator = random.Random(seed)
    return [generator.getrandbits(63) for _ in range(count)]


def _run_rounds(
    tasks: list[tuple],
    workers: int,
    progress: Callable[[int, int], None] | None = None,
) -> list[_RoundTally]:
    """``_probe_round`` over ``tasks`` in order, in this process or ``workers``.

    ``progress(done, total)`` hears each round as it comes back, in order.
    """
    rounds: list[_RoundTally] = []

    def collect(played: Iterable[_RoundTally]) -> list[_RoundTally]:
        for tally in played:
            rounds.append(tally)
            if progress is not None:
                progress(len(rounds), len(tasks))
        return rounds

    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor  # noqa: PLC0415

        with ProcessPoolExecutor(
            max_workers=workers, initializer=worker_django_init
        ) as executor:
            return collect(executor.map(_probe_round, tasks))
    return collect(_probe_round(task) for task in tasks)


def run_probe(
    movement_ctx,
    seeds: Iterable[int],
    lineups: Sequence[Lineup] | None = None,
    workers: int = 1,
    progress: Callable[[int, int], None] | None = None,
) -> ProbeResult:
    """Play one round per seed on ``movement_ctx`` and measure it.

    With no ``lineups`` every seed plays the default-stat rosters. With them, seed
    ``i`` plays ``lineups[i]`` (red roster, blue roster), one round per lineup.
    ``workers`` above 1 plays the rounds across that many processes; the numbers
    are the serial ones. ``progress(done, total)`` is called as each round comes
    back (MECH-25 retro).
    """
    seed_list = list(seeds)
    if lineups is None:
        default: Lineup = (_default_roster("red"), _default_roster("blue"))
        lineups = [default] * len(seed_list)
    tasks: list[tuple] = [
        (red, blue, movement_ctx, seed)
        for seed, (red, blue) in zip(seed_list, lineups, strict=True)
    ]
    rounds = _run_rounds(tasks, workers, progress)

    pooled: dict[str, _RoleTally] = defaultdict(_RoleTally)
    tags_by_pair: Counter = Counter()
    downs_by_pair: Counter = Counter()
    for played in rounds:
        for role, tally in played.roles.items():
            pooled[role].add(tally)
        tags_by_pair.update(played.tags_by_pair)
        downs_by_pair.update(played.downs_by_pair)
    return ProbeResult(
        roles=_role_measures(pooled),
        sharing_by_seed={played.seed: played.sharing for played in rounds},
        by_seed={played.seed: _role_measures(played.roles) for played in rounds},
        team_captures_by_seed={played.seed: played.team_captures for played in rounds},
        who_tags_whom=_per_round_matrix(tags_by_pair, len(rounds)),
        who_downs_whom=_per_round_matrix(downs_by_pair, len(rounds)),
        round_tags=_measure([float(played.tags) for played in rounds]),
        doubles_share=_doubles_share(
            [row for tally in pooled.values() for row in tally.rows]
        ),
        locks=_lock_measures(rounds),
        flips=_flip_measures(rounds),
        base_runs=_base_run_measures(rounds),
        sight=_sight_measures(rounds),
    )
