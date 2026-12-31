import gzip
import math
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from teams.models import Team, Player
from matches.match_file import read_match_file, round_game
from matches.sim_helpers.role_constants import MAX_LIVES, MAX_SHOTS, ROLE_STATS
from matches.sim_helpers.time_constants import (
    SURVIVED_SENTINEL,
    TICK_SECONDS,
)
from matches.tdf_parser import TdfGame, parse_tdf

if TYPE_CHECKING:
    from matches.schedule_generator import ScheduleFixture

# The participant floor every shipped bracket format needs — the engine raises
# "A tournament requires at least 4 participants." below it (``bracket.py``
# build paths + ``Tournament.lock_and_build``). Named here so the CONF-02
# regional-build guard and the Conference-partition authoring rules cite one
# number instead of repeating a literal 4.
MIN_BRACKET_PARTICIPANTS = 4


class Match(models.Model):
    MATCH_TYPES = [
        ("tournament", "Tournament Match"),
        ("friendly", "Friendly Match"),
    ]

    team_red = models.ForeignKey(
        Team, related_name="red_matches", on_delete=models.CASCADE
    )
    team_blue = models.ForeignKey(
        Team, related_name="blue_matches", on_delete=models.CASCADE
    )
    match_type = models.CharField(
        max_length=20, choices=MATCH_TYPES, default="friendly"
    )
    date_played = models.DateTimeField(auto_now_add=True)

    # Round 1 scores (team_red starts as red)
    red_round1_points = models.IntegerField(default=0)
    blue_round1_points = models.IntegerField(default=0)
    red_round1_eliminated = models.BooleanField(default=False)
    blue_round1_eliminated = models.BooleanField(default=False)
    round1_eliminated_at = models.IntegerField(default=SURVIVED_SENTINEL)

    # Round 2 scores (teams switch colors)
    red_round2_points = models.IntegerField(default=0)
    blue_round2_points = models.IntegerField(default=0)
    red_round2_eliminated = models.BooleanField(default=False)
    blue_round2_eliminated = models.BooleanField(default=False)
    round2_eliminated_at = models.IntegerField(default=SURVIVED_SENTINEL)

    # Bonus points for eliminations
    red_bonus_points = models.IntegerField(default=0)
    blue_bonus_points = models.IntegerField(default=0)

    # Match result
    winner = models.ForeignKey(
        Team,
        null=True,
        blank=True,
        related_name="won_matches",
        on_delete=models.SET_NULL,
    )
    # LG-01: optional FK to a Season. Sandbox Matches stay season=NULL.
    # SET_NULL — deleting a Season must NOT cascade-delete its Matches.
    season = models.ForeignKey(
        "matches.Season",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches",
    )
    # LG-02-Part2c-2: optional FK to the owning SeasonPhase. RR Matches gain it;
    # tournament/playoff Matches stay season_phase=NULL (engine consumed verbatim).
    # Legacy phase-less seasons keep season_phase=NULL. SET_NULL — deleting a
    # SeasonPhase must NOT cascade-delete its Matches.
    season_phase = models.ForeignKey(
        "matches.SeasonPhase",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches",
    )
    # LG-02-Part2c-3a: discriminates the two legs of a double_round_robin
    # pairing. single_round_robin, legacy, and tournament/playoff Matches stay
    # leg=1 (the default) ⇒ byte-identical.
    leg = models.PositiveSmallIntegerField(default=1)
    # CONF-01: optional discriminator FK to the owning Conference. RR Matches of
    # a Conference-partitioned Season gain it (stamped on the Round-1 create);
    # zero-Conference Seasons, sandbox, and tournament/playoff Matches stay
    # conference=NULL. SET_NULL — deleting a Conference must NOT cascade-delete
    # its Matches. Left out of the find-or-create key (intra-Conference pairings
    # are already unique within a phase).
    conference = models.ForeignKey(
        "matches.Conference",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches",
    )
    is_completed = models.BooleanField(default=False)

    # UX-01 — the **Manager**: the Account this row belongs to (ADR-0038).
    # NULL = an **Unmanaged row**: readable AND writable by any authenticated
    # Account, and listed to all of them. SET_NULL so removing an Account in
    # Admin demotes its rows to Unmanaged rather than cascading history away.
    #
    # NAMING HAZARD: ``Team.manager`` (this FK, Team -> Account) is NOT
    # ``Team.managed_in_leagues`` (the reverse accessor of
    # ``League.current_team``, Team -> Leagues). Nor is the **Manager** the
    # **Owner** — that is the fictional boss of ADR-0026, never a login.
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches",
    )

    class Meta:
        verbose_name_plural = "Matches"

    def __str__(self):
        return f"{self.team_red.name} vs {self.team_blue.name} ({self.get_match_type_display()})"

    @property
    def red_total_points(self):
        return self.red_round1_points + self.red_round2_points + self.red_bonus_points

    @property
    def blue_total_points(self):
        return (
            self.blue_round1_points + self.blue_round2_points + self.blue_bonus_points
        )

    @property
    def red_rounds_won(self):
        rounds = 0
        if self.red_round1_points > self.blue_round1_points:
            rounds += 1
        if self.red_round2_points > self.blue_round2_points:
            rounds += 1
        return rounds

    @property
    def blue_rounds_won(self):
        rounds = 0
        if self.blue_round1_points > self.red_round1_points:
            rounds += 1
        if self.blue_round2_points > self.red_round2_points:
            rounds += 1
        return rounds

    def calculate_winner(self):
        """Calculate match winner based on rounds won and total points"""
        red_rounds = self.red_rounds_won
        blue_rounds = self.blue_rounds_won

        # Winner determined by rounds won first
        if red_rounds > blue_rounds:
            return self.team_red
        elif blue_rounds > red_rounds:
            return self.team_blue
        else:
            # Tied on rounds, use total points
            if self.red_total_points > self.blue_total_points:
                return self.team_red
            elif self.blue_total_points > self.red_total_points:
                return self.team_blue
            else:
                return None

    def save(self, *args, **kwargs):
        if self.is_completed:
            self.winner = self.calculate_winner()
        super().save(*args, **kwargs)


# GEN-01: persistence-fidelity tiers. Three cumulative tiers
# scores ⊂ combat ⊂ full; ``flush_to_db`` writes only what the tier
# requires, and ``BatchSimulator.ensure_fidelity`` lazily backfills the
# higher-tier rows onto an existing GameRound from (rng_seed +
# roster_snapshot_json + arena_map). See ADR-0029 and GLOSSARY.md
# "Persistence fidelity".
FIDELITY_CHOICES = (
    ("scores", "Scores"),
    ("combat", "Combat"),
    ("full", "Full"),
)
# Module-level dict (NOT a @staticmethod) keyed tier_string → int for
# ordering tiers; importable as ``from matches.models import FIDELITY_RANK``.
# Used by flush_to_db gating and ensure_fidelity's idempotency check.
FIDELITY_RANK = {"scores": 1, "combat": 2, "full": 3}


class GameRound(models.Model):
    """Detailed round tracking with player resources"""

    match = models.ForeignKey(
        Match,
        null=True,
        blank=True,
        related_name="game_rounds",
        on_delete=models.CASCADE,
    )
    round_number = models.IntegerField()  # 1 or 2 for matches, 1 for single rounds

    arena_map = models.ForeignKey(
        "core.ArenaMap",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="game_rounds",
    )
    zone_size = models.IntegerField(null=True, blank=True)

    # add a log of events that happened during the round with associated timestamps
    event_log = models.TextField(blank=True, help_text="Log of events during the round")

    # Teams (for single rounds, match can be null)
    team_red = models.ForeignKey(
        Team,
        related_name="red_game_rounds",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    team_blue = models.ForeignKey(
        Team,
        related_name="blue_game_rounds",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )

    date_played = models.DateTimeField(auto_now_add=True)

    rng_seed = models.BigIntegerField(
        null=True,
        blank=True,
        help_text=(
            "63-bit integer seed passed to random.seed() before simulating "
            "this round; null = round predates SIM-07 / not replayable. "
            "Replay is exact only if rosters and map config are unchanged."
        ),
    )

    # RES-04: per-round cell occupancy snapshot. Populated by _flush_to_db
    # when a map is active (movement_ctx is not None); map-less rounds
    # leave this null. JSON shape: {"<player_id>": {"<r>,<c>": tick_count}}.
    cell_occupancy_json = models.JSONField(null=True, blank=True, default=None)

    # MECH-27: where each player looked, for the cones on the Playback map. Written with
    # the movement events. JSON shape: {"<player_id>": [[tick, degrees], ...]}, 0 being
    # right and 90 down the map's image. Null on map-less rounds and older ones.
    headings_json = models.JSONField(null=True, blank=True, default=None)

    # RV-02: auto-flagged highlights for this round, built by _flush_to_db at
    # round completion. JSON shape: list of typed records sorted by tick,
    # {kind, tick, team, actor, target, points, label}. Null for rounds that
    # predate RV-02 (no backfill, ADR-0004) — drives the events-page
    # Highlights tab.
    highlights_json = models.JSONField(null=True, blank=True, default=None)

    # Round results
    red_points = models.IntegerField(default=0)
    blue_points = models.IntegerField(default=0)
    red_team_eliminated = models.BooleanField(default=False)
    blue_team_eliminated = models.BooleanField(default=False)
    eliminated_at = models.IntegerField(default=SURVIVED_SENTINEL)

    winner = models.ForeignKey(
        Team,
        null=True,
        blank=True,
        related_name="won_game_rounds",
        on_delete=models.SET_NULL,
    )
    # IMPORT-13: who won by the match file ("red", "blue" or "draw"), whose own
    # score includes the 10,000 for a wipe that ``red_points`` leaves out. Blank for
    # every other round, whose winner is worked out from the points.
    recorded_winner = models.CharField(max_length=4, blank=True, default="")
    is_completed = models.BooleanField(default=False)

    # RV-03: whether this round was produced by the simulator (vs a future
    # real-game import path). Drives the diagonal "[Simulated]" watermark on
    # the exported PDF report. Existing rows take the default=True (no backfill,
    # ADR-0004 precedent — rng_seed / cell_occupancy_json / highlights_json).
    is_simulated = models.BooleanField(default=True)

    # GEN-01: persisted persistence-fidelity tier. default="full" because
    # legacy rows already hold events + movement, so ``full`` is TRUE for
    # them (no backfill, ADR-0004). max_length=6 fits "scores"/"combat".
    fidelity = models.CharField(
        max_length=6,
        choices=FIDELITY_CHOICES,
        default="full",
    )
    # GEN-01: the boosted _PlayerData sim-stat inputs per side that drove
    # this round, so ensure_fidelity can re-simulate exactly from
    # (rng_seed + this snapshot + arena_map). None ⇒ unupgradeable (only
    # legacy rows, which are already ``full`` so never reach the re-sim
    # branch — the defensive guard in ensure_fidelity).
    roster_snapshot_json = models.JSONField(null=True, blank=True, default=None)

    # UX-01 — the **Manager**: the Account this row belongs to (ADR-0038).
    # NULL = an **Unmanaged row**: readable AND writable by any authenticated
    # Account, and listed to all of them. SET_NULL so removing an Account in
    # Admin demotes its rows to Unmanaged rather than cascading history away.
    #
    # NAMING HAZARD: ``Team.manager`` (this FK, Team -> Account) is NOT
    # ``Team.managed_in_leagues`` (the reverse accessor of
    # ``League.current_team``, Team -> Leagues). Nor is the **Manager** the
    # **Owner** — that is the fictional boss of ADR-0026, never a login.
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="game_rounds",
    )

    def __str__(self):
        if self.match:
            return f"{self.team_red.name} vs {self.team_blue.name} - Round {self.round_number}"
        else:
            return f"{self.team_red.name} vs {self.team_blue.name} - Single Round"

    def calculate_winner(self):
        if self.recorded_winner:
            sides = {"red": self.team_red, "blue": self.team_blue}
            return sides.get(self.recorded_winner)
        if self.red_points > self.blue_points:
            return self.team_red
        elif self.blue_points > self.red_points:
            return self.team_blue
        else:
            return None

    def save(self, *args, **kwargs):
        if self.is_completed:
            self.winner = self.calculate_winner()
        super().save(*args, **kwargs)

    def get_event_summary(self):
        """Get a summary of events in this round"""
        events = self.events.all()
        return {
            "total_events": events.count(),
            "tags": events.filter(event_type="tag").count(),
            "moves": events.filter(event_type="movement").count(),
            "missiles": events.filter(event_type="missiled").count(),
            "misses": events.filter(event_type="miss").count(),
            "eliminations": events.filter(event_type="elimination").count(),
            "resupplies": events.filter(event_type__startswith="resupply").count(),
            "specials": events.filter(event_type="special").count(),
        }

    def get_player_event_timeline(self, player):
        """Get all events involving a specific player"""
        return self.events.filter(
            models.Q(actor=player) | models.Q(target=player)
        ).order_by("timestamp")

    def get_kill_feed(self):
        """Get chronological list of tags and eliminations for display"""
        return (
            self.events.filter(event_type__in=["tag", "missiled", "elimination"])
            .select_related("actor", "target")
            .order_by("timestamp")
        )


class PlayerRoundState(models.Model):
    """Track individual player resources and performance in a round"""

    class tag_id(models.IntegerChoices):
        none = 0
        red_commander = 1
        red_heavy = 2
        red_scout_1 = 3
        red_scout_2 = 4
        red_ammo = 5
        red_medic = 6
        blue_commander = 7
        blue_heavy = 8
        blue_scout_1 = 9
        blue_scout_2 = 10
        blue_ammo = 11
        blue_medic = 12
        red_base = 13
        blue_base = 14
        neutral_base = 15

    class zones(models.IntegerChoices):
        red_zone = 0
        neutral_zone = 1
        blue_zone = 2

    game_round = models.ForeignKey(
        GameRound, related_name="player_states", on_delete=models.CASCADE
    )
    player = models.ForeignKey(Player, on_delete=models.CASCADE)
    team_color = models.CharField(
        max_length=10, choices=[("red", "Red"), ("blue", "Blue")], default="red"
    )
    role = models.CharField(
        max_length=50, default="commander"
    )  # e.g., "Commander", "Ammo"

    # Starting resources
    starting_lives = models.IntegerField(default=15)
    starting_shots = models.IntegerField(default=30)
    starting_special = models.IntegerField(default=3)
    starting_missiles = models.IntegerField(default=0)  # Only for commander/heavy

    # these are for resets, ability to be resupplied, and ability to be tagged
    last_tagged_id = models.IntegerField(choices=tag_id.choices, default=tag_id.none)
    shields = models.IntegerField(
        default=1
    )  # When 0 player loses a life and is down for 8 seconds
    last_downed_time = models.IntegerField(
        null=True, blank=True
    )  # Timestamp of when player was last downed
    neutral_base_destroyed = models.BooleanField(
        default=False
    )  # true if player has destroyed the neutral base
    opposing_base_destroyed = models.BooleanField(
        default=False
    )  # true if player has destroyed the opposing base
    zone_fallback = models.IntegerField(choices=zones.choices, default=zones.red_zone)
    cell_row = models.IntegerField(null=True, blank=True)
    cell_col = models.IntegerField(null=True, blank=True)

    @property
    def current_zone(self) -> int:
        """Zone index (0=red, 1=neutral, 2=blue) derived from zone_fallback.

        In MAP-02+ this will derive from cell_row/cell_col and the map's zone_data.
        For now the simulator keeps zone_fallback in sync so this is a direct read.
        """
        return self.zone_fallback

    special_active_until = models.IntegerField(
        null=True, blank=True, default=0
    )  # Timestamp until which special is active
    is_hiding = models.BooleanField(default=False)

    # Final resources
    final_lives = models.IntegerField(default=0)
    final_shots = models.IntegerField(default=0)
    final_special = models.IntegerField(default=0)
    final_missiles = models.IntegerField(default=0)
    final_medic_hits = models.IntegerField(default=0)

    #: IMPORT-13: the scorecard the game itself kept, from a match file:
    #: ``{"is_bot", "bot_difficulty", "counts", "mvp"}`` (``match_file.RoundCard``).
    #: Null for a simulated round and for one from a ``.tdf``.
    recorded_card = models.JSONField(null=True, blank=True, default=None)

    # Performance stats
    points_scored = models.IntegerField(default=0)
    tags_made = models.IntegerField(default=0)
    shots_missed = models.IntegerField(default=0)
    times_tagged = models.IntegerField(default=0)
    specials_used = models.IntegerField(default=0)
    own_specials_cancelled = models.IntegerField(default=0)
    enemy_nuke_cancels = models.IntegerField(default=0)
    ally_nuke_cancels = models.IntegerField(default=0)
    medic_lives_removed_from_nuke = models.IntegerField(default=0)
    lives_lost_to_nukes = models.IntegerField(default=0)
    missiles_landed = models.IntegerField(default=0)
    times_missiled = models.IntegerField(default=0)
    resupplies_given = models.IntegerField(default=0)
    combo_resupply_count = models.IntegerField(default=0)
    times_tagged_in_reset_window = models.IntegerField(
        default=0
    )  # tagged while taggable but not yet active (4-7s after downed)
    follow_up_shots = models.IntegerField(
        default=0
    )  # shots fired as follow-ups on high-shield targets
    reaction_shots = models.IntegerField(
        default=0
    )  # shots fired as reactions to being tagged/missed
    ticks_active = models.IntegerField(default=0)  # ticks player was fully active
    ticks_not_targetable = models.IntegerField(
        default=0
    )  # ticks player was in the 0-3s post-down untargetable window
    ticks_reset_window = models.IntegerField(
        default=0
    )  # ticks player was in the 4-7s taggable-but-not-active reset window
    missile_points = models.IntegerField(default=0)  # points awarded from missiles

    # detailed performance stats
    specific_tags = models.JSONField(
        default=dict, help_text="Details of tags made: {target_id: count, ...}"
    )
    """
    example:
    {
        "player_id_1": {
            "tags": 3,
            "tagged_by": 1,
            "missiled": 2,
            "missiled_by": 0,
            },
        "player_id_2": {
            "tags": 3,
            "tagged_by": 1,
            "missiled": 2,
            "missiled_by": 0,
            },
    }
    """

    # Status — tick of final elimination; SURVIVED_SENTINEL (1801) = survived
    was_eliminated_at = models.IntegerField(default=SURVIVED_SENTINEL)

    def __str__(self):
        return f"n:{self.player.name} id:{self.player.id} tclr:{self.team_color} rl:{self.role}"

    @property
    def shot_power(self):
        return ROLE_STATS.get(self.role, {}).get("shot_power", 1)

    @property
    def max_shields(self):
        return ROLE_STATS.get(self.role, {}).get("shield", 1)

    @property
    def max_lives(self):
        return MAX_LIVES.get(self.role, 15)

    @property
    def lives_lost(self):
        return max(
            0, self.times_tagged + self.times_missiled * 2 + self.lives_lost_to_nukes
        )

    @property
    def max_shots(self):
        return MAX_SHOTS.get(self.role, 30)

    @property
    def shots_used(self):
        return max(0, self.tags_made + self.shots_missed)

    @property
    def max_special(self):
        return 99  # limit is 99 at a time

    @property
    def special_cost(self):
        special_chart = {
            "commander": 20,
            "heavy": 100,  # Heavy cannot use specials
            "scout": 10,
            "medic": 10,
            "ammo": 15,
        }
        return special_chart.get(
            self.role, 100
        )  # Default to very high cost if role unknown

    @property
    def can_use_special(self):
        return self.final_special >= self.special_cost

    @property
    def can_capture_base_in_current_zone(self):
        if (
            self.current_zone == self.zones.neutral_zone
            and not self.neutral_base_destroyed
        ):
            return True
        elif (
            self.team_color == "red"
            and self.current_zone == self.zones.blue_zone
            and not self.opposing_base_destroyed
        ):
            return True
        elif (
            self.team_color == "blue"
            and self.current_zone == self.zones.red_zone
            and not self.opposing_base_destroyed
        ):
            return True
        return False

    @property
    def missiles_used(self):
        return max(0, self.missiles_landed)

    def is_resupplyable_at(self, seconds_into_round):
        """Return True if the player can be resupplied at the given second into the round."""
        return self.is_active_at(seconds_into_round)

    def is_active_at(self, seconds_into_round):
        """Check if player is active at a given time (not in downed cooldown).

        TIME-01: this method operates in the **seconds** domain. It is only
        reached by ``ResourceBasedSimulator``, which keeps its existing
        second-internal loop (``db_second = int(second)``) for byte-identical
        behaviour. ``BatchSimulator`` is fully tick-native and routes through
        ``PlayerState.is_active_at`` instead (which uses tick thresholds), so
        the 8 s / 4 s respawn literals here must stay in seconds.
        """
        if self.final_lives == 0:
            return False
        if getattr(self, "last_downed_time", None) is not None:
            if seconds_into_round - self.last_downed_time < 8:
                return False
        return True

    def is_taggable_at(self, seconds_into_round):
        """Return True if the player can be tagged at the given second (not in respawn resettime).

        TIME-01: seconds-domain; RBS-only (see ``is_active_at`` note).
        """
        if self.final_lives == 0:
            return False
        if getattr(self, "last_downed_time", None) is not None:
            if seconds_into_round - self.last_downed_time < 4:
                return False
        return True

    def eliminated_timestamp(self):
        """Render the elimination tick as a MM:SS string (DISPLAY boundary).

        TIME-01: ``was_eliminated_at`` is stored in ticks; convert to seconds
        (÷2) before formatting into minutes/seconds.
        """
        total_seconds = int(self.was_eliminated_at * TICK_SECONDS)
        minutes = total_seconds // 60
        secs = total_seconds % 60
        return f"{minutes}:{secs:02d}"

    # ------------------------------------------------------------------ #
    # Forwarding properties matching the PlayerState duck type so shared
    # combat functions in sim_helpers/combat.py work with both state types.
    # These are pure Python (no DB fields) — no migration required.
    # ------------------------------------------------------------------ #

    @property
    def accuracy(self) -> int:
        return self.player.stat_for_simulation("accuracy", self.role)

    @property
    def survival(self) -> int:
        return self.player.stat_for_simulation("survival", self.role)

    @property
    def flexibility(self) -> int:
        """MECH-24: the Dodge chance stat, like ``survival``."""
        return self.player.stat_for_simulation("flexibility", self.role)

    @property
    def adaptability(self) -> int:
        """CAL-07: part of the Skill rating (``skill.SKILL_AREAS``)."""
        return self.player.stat_for_simulation("adaptability", self.role)

    @property
    def name(self) -> str:
        return self.player.name

    @property
    def player_awareness(self) -> int:
        return self.player.stat_for_simulation("player_awareness", self.role)

    @property
    def game_awareness(self) -> int:
        return self.player.stat_for_simulation("game_awareness", self.role)

    @property
    def resource_awareness(self) -> int:
        return self.player.stat_for_simulation("resource_awareness", self.role)

    @property
    def decision_making(self) -> int:
        return self.player.stat_for_simulation("decision_making", self.role)

    @property
    def stamina(self) -> int:
        return self.player.stat_for_simulation("stamina", self.role)

    @property
    def special_usage(self) -> int:
        return self.player.stat_for_simulation("special_usage", self.role)

    @property
    def resupply_efficiency(self) -> int:
        return self.player.stat_for_simulation("resupply_efficiency", self.role)

    @property
    def resupply_synergy(self) -> int:
        return self.player.stat_for_simulation("resupply_synergy", self.role)

    @property
    def teamwork(self) -> int:
        return self.player.stat_for_simulation("teamwork", self.role)

    @property
    def communication(self) -> int:
        return self.player.stat_for_simulation("communication", self.role)

    @property
    def speed(self) -> int:
        return self.player.stat_for_simulation("speed", self.role)

    @property
    def stamina_hit_modifier(self) -> float:
        penalty_count = getattr(self, "stamina_penalty_count", 0)
        return max(0.5, 1.0 - 0.05 * penalty_count)

    @property
    def last_shot_time(self) -> float:
        return getattr(self, "_last_shot_time", -99.0)

    @last_shot_time.setter
    def last_shot_time(self, value: float) -> None:
        self._last_shot_time = value

    def refresh_from_db(self, using=None, fields=None, **kwargs):
        saved_shot_time = getattr(self, "_last_shot_time", -99.0)
        saved_stamina_penalty = getattr(self, "stamina_penalty_count", 0)
        saved_stamina_next_check = getattr(self, "stamina_next_check_pct", 10)
        # MECH-06: preserve transient memory fields across DB refresh
        saved_player_memory = getattr(self, "player_memory", {})
        saved_medic_hit_times = getattr(self, "medic_hit_times", [])
        saved_score_broadcast_state = getattr(self, "score_broadcast_state", {})
        saved_score_broadcast_next = getattr(self, "score_broadcast_next", 180)
        saved_scout_index = getattr(self, "_scout_index", 1)
        super().refresh_from_db(using=using, fields=fields, **kwargs)
        self._last_shot_time = saved_shot_time
        self.stamina_penalty_count = saved_stamina_penalty
        self.stamina_next_check_pct = saved_stamina_next_check
        self.player_memory = saved_player_memory
        self.medic_hit_times = saved_medic_hit_times
        self.score_broadcast_state = saved_score_broadcast_state
        self.score_broadcast_next = saved_score_broadcast_next
        self._scout_index = saved_scout_index

    @property
    def tag_id_key(self):
        """Common tag-identity accessor used by choose_tag_target in mechanics.py."""
        return self.get_tag_id

    @property
    def get_tag_id(self):
        # Normalize role comparisons (role strings may be lowercase)
        role = str(self.role).lower() if self.role is not None else ""

        if self.team_color == "red":
            if role == "commander":
                return self.tag_id.red_commander
            elif role == "heavy":
                return self.tag_id.red_heavy
            elif role == "scout":
                try:
                    team = self.player.team
                    if self.player_id == team.slot_scout_1_id:
                        return self.tag_id.red_scout_1
                    return self.tag_id.red_scout_2
                except Exception:
                    return self.tag_id.red_scout_1
            elif role == "ammo":
                return self.tag_id.red_ammo
            elif role == "medic":
                return self.tag_id.red_medic
        elif self.team_color == "blue":
            if role == "commander":
                return self.tag_id.blue_commander
            elif role == "heavy":
                return self.tag_id.blue_heavy
            elif role == "scout":
                try:
                    team = self.player.team
                    if self.player_id == team.slot_scout_1_id:
                        return self.tag_id.blue_scout_1
                    return self.tag_id.blue_scout_2
                except Exception:
                    return self.tag_id.blue_scout_1
            elif role == "ammo":
                return self.tag_id.blue_ammo
            elif role == "medic":
                return self.tag_id.blue_medic
        return self.tag_id.none

    @property
    def string_tag_id(self) -> str:
        """MECH-06: string tag identifier matching PlayerState.tag_id format.

        Returns strings like "red_commander", "blue_scout_1", etc. so that the
        player memory system (which uses string tag IDs) works uniformly across
        both PlayerRoundState and PlayerState objects.
        """
        role = str(self.role).lower() if self.role is not None else ""
        color = self.team_color or ""
        if role == "scout":
            # Use a transient scout index if set (by _initialize_players), else default to 1.
            idx = getattr(self, "_scout_index", 1)
            return f"{color}_scout_{idx}"
        return f"{color}_{role}"

    @property
    def get_accuracy(self):
        """Shot accuracy as an integer percentage (0–100)."""
        total = self.tags_made + self.shots_missed
        if total == 0:
            return 0
        return round(self.tags_made / total * 100)

    @property
    def get_mvp(self) -> float:
        """
        SM5 MVP score following official Laserforce rules.
        The player with the highest score on each team is the round MVP.

        See matches/sim_helpers/score_calculator.py for the full formula.
        """
        from matches.sim_helpers.score_calculator import calculate_mvp

        return calculate_mvp(self)

    @property
    def survival_rate(self):
        """Percentage of lives remaining"""
        if self.starting_lives == 0:
            return 0
        return (self.final_lives / self.starting_lives) * 100


class GameEvent(models.Model):
    """Log of all events that occur during a game round"""

    EVENT_TYPES = [
        ("tag", "Tag"),
        ("locking", "Missile Lock Start"),
        ("missiled", "Missile Resolved"),
        ("lock_cancelled", "Missile Lock Cancelled"),
        ("special", "Special Activated"),
        ("miss", "Missed Shot"),
        ("resupply_ammo", "Ammo Resupply"),
        ("resupply_lives", "Medic Heal"),
        ("elimination", "Player Eliminated"),
        ("team_elimination", "Team Eliminated"),
        ("nuke_cancelled", "Nuke Cancelled"),
        ("board_flip", "Board Flip"),
        ("base_run", "Base Run"),
        ("medic_reset", "Medic Reset"),
        # MECH-15: one per player at tick 0 (spawn Cell, starting resources).
        ("game_start", "Game Start"),
        # IMPORT-01: only an Imported round has these.
        ("team_hit", "Team Hit"),
        ("base_hit", "Base Hit"),
        ("missile_miss", "Missile Missed"),
        ("penalty", "Penalty"),
    ]

    game_round = models.ForeignKey(
        "GameRound", related_name="events", on_delete=models.CASCADE
    )
    timestamp = models.IntegerField(
        help_text="Ticks into the round (0-1800 for a 15 min game; 1 tick = 0.5 s)"
    )
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES)

    # Primary actor (the one performing the action)
    actor = models.ForeignKey(
        Player, related_name="events_as_actor", on_delete=models.CASCADE
    )

    # Target (the one receiving the action, if applicable)
    target = models.ForeignKey(
        Player,
        related_name="events_as_target",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )

    # Event details
    points_awarded = models.IntegerField(
        default=0, help_text="Points awarded for this event"
    )
    description = models.TextField(
        blank=True, help_text="Human-readable description of the event"
    )

    # Additional context (stored as JSON-like text or use JSONField if using PostgreSQL)
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Additional data: lives_remaining, shots_used, special_type, etc.",
    )

    class Meta:
        ordering = ["timestamp"]
        indexes = [
            models.Index(fields=["game_round", "timestamp"]),
            models.Index(fields=["event_type"]),
            models.Index(fields=["actor"]),
        ]

    def __str__(self):
        if self.target:
            return f"[{self.timestamp}t] {self.actor.name} -> {self.get_event_type_display()} -> {self.target.name}"
        else:
            return f"[{self.timestamp}t] {self.actor.name} -> {self.get_event_type_display()}"

    @property
    def formatted_timestamp(self):
        """Convert the tick timestamp to MM:SS format (DISPLAY boundary).

        TIME-01: ``timestamp`` is stored in ticks; convert to seconds (÷2)
        before formatting into minutes/seconds.
        """
        total_seconds = int(self.timestamp * TICK_SECONDS)
        minutes = total_seconds // 60
        seconds = total_seconds % 60
        return f"{minutes:02d}:{seconds:02d}"

    def get_event_icon(self):
        """Return an emoji/icon for display purposes"""
        icons = {
            "tag": "🎯",
            "missiled": "🚀",
            "locking": "🔒",
            "special": "⚡",
            "miss": "❌",
            "movement": "🏃",
            "resupply_ammo": "📦",
            "resupply_lives": "💚",
            "elimination": "💀",
            "team_elimination": "☠️",
            "base_capture": "🚩",
            "game_start": "🏁",
        }
        return icons.get(self.event_type, "•")


class ActualGameLog(models.Model):
    """IMPORT-01: the original ``.tdf`` file of an Imported round (ADR-0051)."""

    game_round = models.OneToOneField(
        GameRound, related_name="actual_game_log", on_delete=models.CASCADE
    )
    content = models.BinaryField(help_text="The file's bytes, gzipped")
    sha256 = models.CharField(max_length=64, db_index=True)
    filename = models.CharField(max_length=255, blank=True, default="")
    #: The ``fps_sm5`` map played on (record 101); blank for a real log.
    map_key = models.CharField(max_length=100, blank=True, default="")
    duration_ticks = models.IntegerField()
    #: False for an older log, which records no lives or shots during play.
    has_counters = models.BooleanField()
    #: The log's entity id -> Player id, for reading its positions.
    entity_players = models.JSONField(default=dict)
    imported_at = models.DateTimeField(auto_now_add=True)
    #: IMPORT-07: shared by every log of one Imported game (``imported_games``).
    game_key = models.CharField(max_length=32, db_index=True, default="")
    #: The map the log names (record 101, or an ``fps_sm5`` mission line).
    map_name = models.CharField(max_length=100, blank=True, default="")
    #: The ``n`` of an ``fps_sm5`` mission line's ``round <n>``; null otherwise.
    round_in_game = models.PositiveSmallIntegerField(null=True, blank=True)
    #: IMPORT-13: ``content`` is this round's part of an ``fps_sm5`` match file
    #: (``MatchFile.round_only``) and not a ``.tdf``. ``sha256`` is then the whole
    #: match's, so every round of it has the same one.
    is_match_file = models.BooleanField(default=False)
    #: The mode a match file names; only Space Marines 5 is imported so far.
    game_mode = models.CharField(max_length=20, default="sm5")
    #: A debug command was used in the match, so its results do not count.
    is_test = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"Log of Round {self.game_round_id}"

    def read_game(self) -> TdfGame:
        """The game parsed again from the kept file, positions included."""
        data = gzip.decompress(bytes(self.content))
        if self.is_match_file:
            file = read_match_file(data)
            return round_game(file, file.round_numbers[0])
        return parse_tdf(data)


# ====================================================================
# LG-01 — League / Season foundation
# ====================================================================


class League(models.Model):
    """A League — the container for a sequence of Seasons.

    See ADR-0014 for the model decision. The active-Season invariant
    (≤1 non-completed Season per League) is enforced on the Season
    side via ``Season.clean``.
    """

    MODE_CHOICES = (
        ("sandbox", "Sandbox"),
        ("league", "League"),
        ("multiplayer", "Multiplayer"),
    )
    STATE_CHOICES = (
        ("active", "Active"),
        ("archived", "Archived"),
    )
    # UX-01 — DORMANT this slice: nothing reads it. Ships as a column plus one
    # create-League control so the forward-compatible marker is authored from
    # day one; League membership / joining / invitations are deferred
    # (ADR-0038). Mirrors the LG-02-Part2c-3b ``SeasonPhase.tournament_mode``
    # dormant-column precedent.
    VISIBILITY_CHOICES = (
        ("closed", "Closed"),
        ("open", "Open"),
    )

    name = models.CharField(max_length=100)
    mode = models.CharField(max_length=16, choices=MODE_CHOICES, default="league")
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default="active")
    created_at = models.DateTimeField(auto_now_add=True)
    # LG-01g: the Team this League's user manages (picked by the TEAM >
    # Schedule sidebar entry's default target). Auto-set at League create
    # time to the alphabetically-first generated Team; SET_NULL on Team
    # delete (the LG-01g sidebar / view fallback chain handles None).
    current_team = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_in_leagues",
    )
    # Each League owns its own pool of free agents (Players on no
    # competitive roster). The pool is a dedicated Team created at
    # League-create time; ``Team.objects.regular()`` hides any Team
    # referenced here so per-League pools never leak into competitive
    # team lists. SET_NULL on Team delete.
    free_agent_pool = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="free_agent_pool_for",
    )
    # FIN-01 — per-League team finance toggle. OFF ⇒ the entire finance
    # subsystem is inert (money mood axis byte-identical to today, zero
    # TeamSeasonFinance rows, Player.salary stays None). An ADDITIONAL gate
    # ON TOP of _is_career_league(league).
    finance_enabled = models.BooleanField(default=False)
    # FIN-05 — luxury-tax challenge-mode firing. When ON, the owner fires the
    # Manager outright any Season their Current team pays the luxury tax,
    # independent of cumulative owner mood. Create-time only; inert unless
    # finances are enabled.
    challenge_fired_luxury_tax = models.BooleanField(default=False)

    # UX-01 — the **Manager**: the Account this row belongs to (ADR-0038).
    # NULL = an **Unmanaged row**: readable AND writable by any authenticated
    # Account, and listed to all of them. SET_NULL so removing an Account in
    # Admin demotes its rows to Unmanaged rather than cascading history away.
    #
    # NAMING HAZARD: ``Team.manager`` (this FK, Team -> Account) is NOT
    # ``Team.managed_in_leagues`` (the reverse accessor of
    # ``League.current_team``, Team -> Leagues). Nor is the **Manager** the
    # **Owner** — that is the fictional boss of ADR-0026, never a login.
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="leagues",
    )
    visibility = models.CharField(
        max_length=16,
        choices=VISIBILITY_CHOICES,
        default="closed",
    )

    def __str__(self) -> str:
        return self.name

    @property
    def active_season(self) -> "Season | None":
        """The single non-completed Season in this League, or None.

        Returns the most-recently-created non-completed Season
        (excludes Seasons in state ``completed``). The active-Season
        invariant (≤1 non-completed Season per League, enforced by
        ``Season.clean``) guarantees this is well-defined.
        """
        return self.seasons.exclude(state="completed").order_by("-id").first()


class Season(models.Model):
    """A Season inside a League — one schedulable round-robin run.

    State machine: ``draft → active → completed``. The active-Season
    invariant (``clean``) ensures at most one non-completed Season
    lives in a given League at any time. See ADR-0014 for the model
    decision and ADR-0015 for the schedule-on-demand algorithm.
    """

    STATE_CHOICES = (
        ("draft", "Draft"),
        ("active", "Active"),
        ("completed", "Completed"),
    )
    SCHEDULE_FORMAT_CHOICES = (("single_round_robin", "Single round-robin"),)
    # LG-01j — per-Season arena map configuration enum.
    MAP_MODE_CHOICES = (
        ("none", "3-zone fallback"),
        ("single", "Single map"),
        ("random_per_round", "Random per Round"),
        ("rotate_by_matchday", "Rotate by matchday"),
        ("rotate_by_conference", "Rotate by Conference"),
    )

    league = models.ForeignKey(
        League,
        on_delete=models.CASCADE,
        related_name="seasons",
    )
    name = models.CharField(max_length=100)
    start_date = models.DateField()  # required, no default
    teams = models.ManyToManyField(
        "teams.Team",
        related_name="enrolled_seasons",
    )
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default="draft")
    schedule_format = models.CharField(
        max_length=32,
        choices=SCHEDULE_FORMAT_CHOICES,
        default="single_round_robin",
    )
    starting_team_ids_json = models.JSONField(null=True, blank=True, default=None)
    champion_team = models.ForeignKey(
        "teams.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="seasons_won",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # LG-01j — per-Season arena map config (picked at create-League time).
    map_mode = models.CharField(
        max_length=32,
        choices=MAP_MODE_CHOICES,
        default="none",
    )
    map_pool = models.ManyToManyField(
        "core.ArenaMap",
        blank=True,
        related_name="seasons_using_pool",
    )
    starting_map_pool_ids_json = models.JSONField(null=True, blank=True, default=None)
    # SUB-01 — author-ordered Season-level arena-map rotation list (live) +
    # its activation snapshot. Used by the ``rotate_by_matchday`` map mode;
    # author order is PRESERVED (NOT id-sorted) in both, since the matchday
    # index keys directly into the ordered list.
    map_rotation_ids_json = models.JSONField(null=True, blank=True, default=None)
    starting_map_rotation_ids_json = models.JSONField(
        null=True, blank=True, default=None
    )
    # PLAY-01 — Celery job id of the in-flight async run. The async enqueue
    # views SET it; the task CLEARS it (= None) in its finally. Render/poll
    # treats a TERMINAL AsyncResult (status not "running") as "no active run"
    # regardless of this column.
    active_play_job_id = models.CharField(
        max_length=255, null=True, blank=True, default=None
    )
    # PLAY-01 — cooperative between-fixture cancel flag. Async enqueue views
    # CLEAR it (= False) at enqueue; play_cancel SETS it (= True); the task
    # READS it (top + between fixtures), never writes it.
    play_cancel_requested = models.BooleanField(default=False)
    # UXP-09 — whole-Season builder outputs (award set, League Leaders boards,
    # dashboard leader snippets) for a COMPLETED Season, written lazily on
    # first read by ``matches.season_snapshot``. Never set while in progress.
    summary_snapshot_json = models.JSONField(null=True, blank=True, default=None)

    def __str__(self) -> str:
        return f"{self.league.name} — {self.name}"

    def clean(self) -> None:
        """Validate the active-Season invariant.

        Raises ``django.core.exceptions.ValidationError`` if saving
        would yield more than one non-``completed`` Season in this
        League. Excludes ``self`` so re-saving an existing active
        Season does not trip the check against itself.
        """
        conflicting = (
            Season.objects.filter(league=self.league)
            .exclude(state="completed")
            .exclude(pk=self.pk)
        )
        if self.state != "completed" and conflicting.exists():
            raise ValidationError(
                "Only one non-completed Season is allowed per League."
            )
        # LG-01j — defensive enum-value check on map_mode (the field-level
        # ``choices`` already validates this on ``full_clean()``, but a
        # raw admin-side assignment to an unknown literal would otherwise
        # round-trip through ``save()`` unchecked). M2M pool-count rules
        # live form-side (CreateLeagueForm.clean) + admin-side
        # (SeasonAdmin), NOT here — M2M rows aren't visible to
        # ``Model.clean()``.
        valid_map_modes = {value for value, _ in self.MAP_MODE_CHOICES}
        if self.map_mode not in valid_map_modes:
            raise ValidationError({"map_mode": "Unknown map mode."})

    @transaction.atomic
    def start_season(self) -> None:
        """draft -> active transition.

        Validates ``self.teams.count() >= 2``. Snapshots
        ``starting_team_ids_json = sorted([t.id for t in
        self.teams.all()])`` (ascending). Sets ``state="active"``;
        saves.
        """
        if self.teams.count() < 2:
            raise ValidationError(
                "A Season requires at least 2 enrolled teams to start."
            )
        # CONF-06 — ``rotate_by_conference`` resolves every fixture's map from
        # its own Conference's rotation, so activation is refused unless the
        # partition exists AND every Conference has authored at least 1 map;
        # otherwise the mode silently degrades to the 3-zone fallback all season.
        conferences = list(self.conferences.all())
        if self.map_mode == "rotate_by_conference":
            if len(conferences) < 2 or any(
                not (c.map_rotation_ids_json or []) for c in conferences
            ):
                raise ValidationError(
                    "A Season with map mode 'Rotate by Conference' requires at "
                    "least 2 conferences, each with at least 1 rotation map."
                )
        self.starting_team_ids_json = sorted(t.id for t in self.teams.all())
        # LG-01j — snapshot the map pool at activation time, mirroring
        # the ``starting_team_ids_json`` precedent (sorted asc by id for
        # determinism). Empty pool ⇒ ``[]`` (NOT ``None``); ``None``
        # remains the pre-activation sentinel.
        self.starting_map_pool_ids_json = sorted(m.id for m in self.map_pool.all())
        # SUB-01 — snapshot the rotation list at activation, author order
        # PRESERVED (``list(...)``, NOT ``sorted(...)``). Empty/None ⇒ ``[]``.
        self.starting_map_rotation_ids_json = list(self.map_rotation_ids_json or [])
        # CONF-01 — snapshot each Conference's team-id set at activation
        # (sorted asc), mirroring ``starting_team_ids_json``. No-op for a
        # zero-Conference Season.
        for conf in conferences:
            conf.starting_team_ids_json = sorted(t.id for t in conf.teams.all())
            # CONF-06 — snapshot the rotation, author order PRESERVED
            # (``list(...)``, NOT ``sorted(...)``). Empty/None ⇒ ``[]``.
            conf.starting_map_rotation_ids_json = list(conf.map_rotation_ids_json or [])
            conf.save(
                update_fields=[
                    "starting_team_ids_json",
                    "starting_map_rotation_ids_json",
                ]
            )
        self.state = "active"
        self.save()
        # CONF-04 — Start Season is the EARLIEST moment at which every input is
        # frozen: the Conference partition (snapshotted just above) and the phase
        # composition (authored at create). Appending the Worlds phase here, and
        # not lazily when qualification first resolves, is what stops
        # ``complete_if_finished`` from flipping the Season to ``completed`` with
        # a NULL champion at the instant the regional phase finishes (ADR-0037).
        # A no-op for a 0/1-Conference Season, so the flat path is unchanged.
        self._ensure_worlds_phase()
        # LG-02-Part2c-3c — a FIRST-phase mid-season tournament
        # (strength / unseeded, no preceding RR) builds the instant the Season
        # activates. The method is idempotent and no-ops for a standings first
        # phase (the gate requires a prior; a standings phase can never be
        # first per the compose guard).
        self.activate_pending_tournament_phase()

    @transaction.atomic
    def complete_if_finished(self) -> None:
        """active -> completed (idempotent).

        LG-02-Part2c-1 — REWRITTEN to gate on the FINAL phase (last
        ordinal) being complete, then stamp the champion from that
        phase's type. No-op if ``self.state != "active"``.

        For a single-RR-phase Season (explicit or the implicit
        ``pk is None`` fallback), the final phase IS that RR phase,
        ``_phase_complete(final_phase) == _is_finished()``, and the
        champion is stamped from ``compute_standings(...)[0]`` — the
        same state flip + same ``champion_team`` id as before this slice.
        """
        if self.state != "active":
            return
        phases = self.ordered_phases()
        final_phase = phases[-1]
        if not self._phase_complete(final_phase):
            return
        self._stamp_champion_for_final_phase(final_phase)

    # ------------------------------------------------------------------
    # LG-02-Part2c-1 — phase cursor + tournament-embed lifecycle
    # ------------------------------------------------------------------

    def current_phase(self) -> "SeasonPhase | None":
        """Return the first INCOMPLETE phase by ordinal, or ``None``.

        Pure read-derivation (no DB write, no RNG). A phase-less /
        single-RR-phase Season returns its (implicit or explicit)
        ``round_robin`` phase while the RR is unfinished, then ``None``
        once finished — exactly mirroring "the Season is done when all
        fixtures are played".
        """
        for phase in self.ordered_phases():
            if not self._phase_complete(phase):
                return phase
        return None

    def _phase_complete(self, phase: "SeasonPhase") -> bool:
        """Private phase-completion helper — the single derivation site.

        Lives on ``Season`` (NOT ``SeasonPhase``) so it can reach
        ``scheduled_fixtures()`` / ``_is_finished()`` without a
        back-reference dance.

        * ``round_robin`` ⇒ ``_is_finished()`` (the existing
          all-fixtures-played check; byte-identical to today for the
          one-RR-phase case).
        * ``tournament`` ⇒ ``_tournament_phase_complete`` (built AND drained;
          CONF-02 — for a >= 2-Conference Season that means EVERY regional
          bracket has drained, and it reduces to the old single-bracket check
          when there are none).
        * any other (inert this slice) ⇒ ``False`` (the cursor parks on
          it; the compose guard forbids composing one, so unreachable).
        """
        if phase.phase_type == "round_robin":
            if phase.pk is None:
                # implicit fallback (phase-less Season) — byte-identical
                # legacy whole-season path (LG-02-Part2c-2).
                return self._is_finished()
            return self._rr_phase_complete(phase)
        if phase.phase_type == "tournament":
            return self._tournament_phase_complete(phase)
        if phase.phase_type == "member_night":
            return self._member_night_phase_complete(phase)
        return False

    def _tournament_phase_complete(self, phase) -> bool:
        """CONF-02 — a tournament phase is complete IFF EVERY bracket drained.

        Sibling of ``_rr_phase_complete`` / ``_member_night_phase_complete``.
        For a >= 2-Conference Season this is the completion gate of ADR-0035:
        the phase does not advance until every one of its N regional brackets
        has crowned its Conference champion.

        Byte-identical for a 0/1-Conference Season by inspection: with no
        regional rows ``tournaments_for_phase`` returns ``[phase.tournament]``
        exactly when ``phase.tournament_id is not None`` and ``[]`` otherwise,
        so this reduces to the old ``tournament_id is not None and
        tournament.state == "completed"``.
        """
        tournaments = self.tournaments_for_phase(phase)
        return bool(tournaments) and all(t.state == "completed" for t in tournaments)

    def _member_night_phase_complete(self, phase) -> bool:
        """LG-07a — DERIVED member_night completion (no stored state; ADR-0033).

        A member_night phase is complete IFF:
          * at least one member-night Match exists for it AND every such Match
            is ``is_completed``; OR
          * no Site in the pool has >= MIN_POOL available players (nobody to
            play — the phase auto-completes so the cursor never parks forever
            on an empty Site pool).

        Before setup ⇒ 0 games ⇒ falls to the pool branch (cursor parks while a
        viable Site exists). During the drain ⇒ >=1 game AND some
        ``is_completed=False`` ⇒ incomplete. After the drain ⇒ all complete ⇒
        complete (cursor advances).
        """
        from .member_night import MIN_POOL  # deferred import; pure module

        games = Match.objects.filter(season_phase=phase)
        if games.exists():
            return not games.filter(is_completed=False).exists()
        pool_by_site = self._member_night_pool_by_site()
        return not any(len(pool) >= MIN_POOL for pool in pool_by_site.values())

    def _member_night_pool_by_site(self) -> "dict[str, list[tuple[int, float]]]":
        """LG-07a — gather the member-night Player pool grouped by Site.

        Pool = the Season's enrolled-Team Players (active slots AND bench, i.e.
        ``team.players.all()``) PLUS the League's ``free_agent_pool`` Players,
        grouped by ``Player.home_site``. Mirrors the ``_developing_players``
        enrolled+free-agent precedent. A blank ``home_site`` groups under ``""``
        (a single bucket; viability still needs >= MIN_POOL there).

        Used by BOTH ``_member_night_phase_complete`` (the "no viable Site"
        fallback) and the setup view (the draw).
        """
        team_ids = list(self.starting_team_ids_json or []) or [
            t.id for t in self.teams.all()
        ]
        seen: set[int] = set()
        by_site: dict[str, list[tuple[int, float]]] = {}

        def _add(player):
            if player.pk in seen:
                return
            seen.add(player.pk)
            by_site.setdefault(player.home_site, []).append(
                (player.id, player.overall_rating)
            )

        for team in Team.objects.filter(id__in=team_ids).prefetch_related("players"):
            for player in team.players.all():
                _add(player)
        pool = self.league.free_agent_pool
        if pool is not None:
            for player in pool.players.all():
                _add(player)
        return by_site

    def _rr_phase_complete(self, phase: "SeasonPhase") -> bool:
        """True iff every fixture of THIS RR phase has a persisted GameRound.

        LG-02-Part2c-2 — per-phase analogue of ``_is_finished``. Scoped by
        ``match__season_phase=phase`` so RR1 must finish before RR2 opens.
        Only called for a PERSISTED RR phase (``pk is not None``); the
        implicit fallback routes through ``_is_finished`` in
        ``_phase_complete``.
        """
        phase_fixtures = self._fixtures_for_phase(phase)
        if not phase_fixtures:
            return False
        rounds_qs = GameRound.objects.filter(match__season_phase=phase).select_related(
            "match"
        )
        # LG-02-Part2c-3a: the played-keys gain ``leg`` (from ``gr.match.leg``)
        # so a double_round_robin phase requires BOTH legs of every pairing
        # before it completes. For single_round_robin every leg == 1.
        played_keys: set[tuple[frozenset[int], int, int]] = set()
        for game_round in rounds_qs:
            match = game_round.match
            if match is None or match.team_red_id is None or match.team_blue_id is None:
                continue
            played_keys.add(
                (
                    frozenset({match.team_red_id, match.team_blue_id}),
                    game_round.round_number,
                    match.leg,
                )
            )
        for fixture in phase_fixtures:
            key = (
                frozenset({fixture.team_a_id, fixture.team_b_id}),
                fixture.round_number,
                fixture.leg,
            )
            if key not in played_keys:
                return False
        return True

    def _fixtures_for_phase(self, phase: "SeasonPhase") -> "list[ScheduleFixture]":
        """Return THIS phase's OFFSET fixtures (LG-02-Part2c-2).

        The single place ``_rr_phase_complete`` reads its fixtures from, so
        completion and play agree on the global-continuous matchday offset.
        Selects the matching ``scheduled_fixtures_by_phase()`` entry by ``pk``;
        returns ``[]`` when the phase contributes no fixtures.
        """
        if phase.pk is None:
            return []
        for candidate, fixtures in self.scheduled_fixtures_by_phase():
            if candidate.pk == phase.pk:
                return fixtures
        return []

    def _preceding_phase(self, phase: "SeasonPhase") -> "SeasonPhase | None":
        """Return the phase one ordinal lower than ``phase``, or ``None``."""
        prior = None
        for candidate in self.ordered_phases():
            if candidate.ordinal == phase.ordinal:
                return prior
            prior = candidate
        return None

    def _final_standings_for_phase(
        self, phase, conference=None
    ) -> "list[StandingsRow]":
        """Assemble the exact ``compute_standings`` inputs ``_stamp_champion``
        used, so the playoff seeding rank == the single-RR-phase champion
        order.

        Input shape (byte-for-byte the old ``_stamp_champion`` assembly):
        8-key match dicts (no ``date_played``), ``enrolled_teams`` from
        ``starting_team_ids_json``, ``season_rounds`` omitted. The ``phase``
        argument is carried for forward compatibility (per-phase Match
        scoping is deferred); all season Matches are RR Matches this slice
        (tournament Matches stay ``season=NULL``), so they never pollute
        the query.

        CONF-02 — the additive ``conference`` parameter scopes the derivation to
        one Conference (ADR-0035): the team corpus becomes that Conference's own
        snapshot and the Match corpus gains the ``Match.conference``
        discriminator CONF-01 stamps. ``conference is None`` is byte-identical
        to the pre-CONF-02 Season-wide query.
        """
        from .standings import compute_standings

        if conference is not None:
            team_ids = list(conference.starting_team_ids_json or [])
            matches_qs = Match.objects.filter(
                season=self, conference=conference, is_completed=True
            ).exclude(season_phase__phase_type="member_night")
        else:
            team_ids = self.starting_team_ids_json or []
            matches_qs = Match.objects.filter(season=self, is_completed=True).exclude(
                season_phase__phase_type="member_night"
            )
        completed_matches: list[dict] = []
        for match in matches_qs:
            completed_matches.append(
                {
                    "match_id": match.id,
                    "team_red_id": match.team_red_id,
                    "team_blue_id": match.team_blue_id,
                    "winner_team_id": match.winner_id,
                    "red_rounds_won": match.red_rounds_won,
                    "blue_rounds_won": match.blue_rounds_won,
                    "red_total_points": match.red_total_points,
                    "blue_total_points": match.blue_total_points,
                }
            )
        enrolled_teams = list(
            Team.objects.filter(id__in=team_ids).values_list("id", "name")
        )
        return compute_standings(completed_matches, enrolled_teams)

    @transaction.atomic
    def activate_pending_tournament_phase(self) -> None:
        """Auto-build the seeded tournament bracket for the pending phase.

        LG-02-Part2c-3c — GENERALIZED from the standings-only playoff build to
        the per-phase ``tournament_mode`` branch. Idempotent no-op unless the
        cursor is on an unbuilt, persisted ``tournament`` phase.

        Gating:

        * ``standings`` (season-ending) — REQUIRES a preceding phase that is
          complete (seeds from its final standings). The compose guard
          guarantees a ``standings`` phase always has a preceding RR phase.
        * ``strength`` / ``unseeded`` (mid-season) — the preceding phase is
          PERMITTED to be ``None`` (a non-standings first phase). When a prior
          DOES exist it must still be complete (the RR-loop barrier guarantees
          this, but the check is kept).

        Builds the seeded order via ``_seed_order_for_phase``, creates the
        ``Tournament`` + ``TournamentParticipant`` rows (``seed = position+1``,
        byte-identical to today's standings ``seed = row.rank``), wires it onto
        the phase, then ``lock_and_build()``s the bracket so matchups are
        visible immediately.

        CONF-02 — in a Season with **two or more** Conferences the build fans
        out to one regional ``Tournament`` per Conference (ADR-0035), linked by
        ``Tournament.season_phase`` / ``Tournament.conference`` and left OFF
        ``SeasonPhase.tournament``. A 0/1-Conference Season keeps the single
        Season-wide bracket on ``phase.tournament`` exactly as before. The whole
        method is atomic, so a failure part-way through the N regional builds
        rolls all N back and the next activation retries cleanly.

        CONF-04 — the two leading calls are the Worlds RECOVERY hooks
        (ADR-0037). This method runs after every scheduled Round, so a Season
        already ACTIVE when that slice shipped gains its Worlds phase here
        rather than through a data migration. Their ORDER is load-bearing: the
        build resolves the phase the ensure just created.
        """
        # Placing the build BEFORE the ``current_phase()`` read also closes a
        # structural hazard: were the cursor ever to reach the Worlds phase with
        # this method running, the ``len(conferences) >= 2`` branch below would
        # fan regional brackets out onto it. Building first sets
        # ``phase.tournament_id``, so the existing ``tournament_id is not None``
        # guard fires and the fan-out is unreachable. Do NOT add a
        # ``tournament_mode`` guard to that branch — the ordering IS the guard.
        # The return value short-circuits the build: no Worlds phase means
        # there is nothing to build, and it saves re-resolving the phase (and,
        # for a flat Season, every query behind it) on a method that runs after
        # EVERY simulated Round.
        if self._ensure_worlds_phase() is not None:
            self.build_pending_worlds_bracket()
        phase = self.current_phase()
        if phase is None:
            return
        if phase.phase_type != "tournament":
            return
        if phase.tournament_id is not None:
            return
        if phase.pk is None:
            return
        prior = self._preceding_phase(phase)
        if phase.tournament_mode == "standings":
            if prior is None or not self._phase_complete(prior):
                return
        else:
            # strength / unseeded — prior is permitted to be None; when a prior
            # exists it must still be complete.
            if prior is not None and not self._phase_complete(prior):
                return
        conferences = self.ordered_conferences()
        if len(conferences) >= 2:
            # CONF-02 — regional playoffs: one Tournament per Conference
            # (ADR-0035). ``SeasonPhase.tournament`` deliberately stays NULL;
            # the N brackets are reached through ``phase.regional_tournaments``.
            if phase.regional_tournaments.exists():
                # CONF-03 — the brackets are already built, so the only work left
                # is to seed any Last-chance bracket whose Regional playoff has
                # since crowned its champion. This makes activation a RECOVERY
                # hook: it is called after every scheduled Round
                # (entrypoints.py:955, :984), so a Season can never be stranded
                # with a permanently unseeded bracket.
                self.seed_pending_last_chance_brackets(phase)
                return  # idempotence guard for the regional path
            for conference in conferences:
                self._build_tournament_for_phase(phase, conference=conference)
            # CONF-03 — only the FINAL tournament phase qualifies for Worlds, and
            # only it gets Last-chance brackets (ADR-0036). Created EAGERLY and
            # UNSEEDED so the cached ``tournaments_for_phase`` lists in the drain
            # loops already contain them. On this first activation no Regional
            # playoff has a champion yet, so seeding is deliberately NOT called.
            final_phase = self._final_tournament_phase()
            if final_phase is not None and final_phase.pk == phase.pk:
                for conference in conferences:
                    self._build_last_chance_tournament(phase, conference)
            return

        tournament = self._build_tournament_for_phase(phase)
        if tournament is None:
            return
        phase.tournament = tournament
        phase.save(update_fields=["tournament"])

    def _build_tournament_for_phase(
        self, phase, conference=None
    ) -> "Tournament | None":
        """CONF-02 — build EXACTLY ONE bracket for ``phase`` (ADR-0035).

        The extraction of the old inline build body, parameterised by
        Conference. ``conference is None`` reproduces the pre-CONF-02
        Season-wide bracket byte-for-byte (both new linkage columns left NULL,
        Season-wide seeding, the old ``"<season> Playoffs"`` /
        ``"<season> Tournament"`` naming). ``conference is not None`` builds a
        regional bracket: Conference-scoped seeding, a Conference-qualified
        name, and both linkage columns written.

        ``phase.tournament_cut`` applies PER Conference, so a cut of 4 in a
        2-Conference Season yields two 4-team brackets. An empty seed order is a
        no-op: no ``Tournament`` row is created and ``None`` is returned.

        Does NOT write ``phase.tournament`` — wiring the single-bracket embed
        pointer is the caller's job, which is what keeps the two storage paths
        from ever both firing for one phase.
        """
        order = self._seed_order_for_phase(phase, conference=conference)
        if phase.tournament_cut:
            order = order[: phase.tournament_cut]
        if not order:
            return None
        if conference is not None and len(order) < MIN_BRACKET_PARTICIPANTS:
            # CONF-02 defensive guard — a Conference too small to field a bracket
            # is SKIPPED rather than allowed to raise out of ``lock_and_build``.
            # Without this, the ValidationError propagates out of the
            # ``@transaction.atomic`` activation and rolls back the whole
            # play-week that triggered it, so the Season can never finish the
            # round-robin: every retry re-simulates and re-fails. The authoring
            # surfaces (the create form's ``4 * N`` guard and the
            # manage-conferences partition rule) stop this being reachable for
            # new Seasons; this keeps an already-partitioned or admin-edited one
            # from bricking. The Season-wide (``conference is None``) path is
            # deliberately left strict — byte-identical to pre-CONF-02.
            return None
        if conference is not None:
            if phase.tournament_mode == "standings":
                name = f"{self.name} — {conference.name} Playoffs"
            else:
                name = f"{self.name} — {conference.name} Tournament"
        elif phase.tournament_mode == "standings":
            name = f"{self.name} Playoffs"
        else:
            name = f"{self.name} Tournament"
        tournament = Tournament.objects.create(
            name=name,
            format=phase.tournament_format,
            team_assembly="preset",
            state="setup",
            final_series_length=phase.final_series_length,
            semifinal_series_length=phase.semifinal_series_length,
            quarterfinal_series_length=phase.quarterfinal_series_length,
            earlier_series_length=phase.earlier_series_length,
            wb_advancers=phase.wb_advancers,
            lb_advancers=phase.lb_advancers,
            swiss_rounds=phase.swiss_rounds,
            # UX-01 — an embedded Tournament inherits its League's **Manager**
            # (ADR-0038 §2.3): it is still its own Ownership root, so the
            # invariant is preserved by propagation at creation, not by
            # treating ``season_phase`` as an ownership parent.
            manager=self.league.manager,
            **(
                {
                    "season_phase": phase,
                    "conference": conference,
                    # CONF-03 — a regional build is always a Regional playoff
                    # (ADR-0036); the Last-chance bracket has its own builder
                    # because it must be created UNSEEDED. ``conference is
                    # None`` leaves ``qualifier_stage`` at its "" default, so
                    # the Season-wide path stays byte-identical.
                    "qualifier_stage": "regional_playoff",
                }
                if conference is not None
                else {}
            ),
        )
        for position, team_id in enumerate(order):
            TournamentParticipant.objects.create(
                tournament=tournament,
                team_id=team_id,
                seed=position + 1,
            )
        tournament.lock_and_build()
        return tournament

    def _build_last_chance_tournament(self, phase, conference) -> "Tournament | None":
        """CONF-03 — build ``conference``'s Last-chance qualifier bracket (ADR-0036).

        Created EAGERLY at phase activation but UNSEEDED: the row exists with
        ``state="setup"``, ZERO ``TournamentParticipant`` rows, ZERO
        ``BracketNode`` rows and ``lock_and_build()`` NOT yet called. That is
        load-bearing, not an oversight — the field cannot be computed until the
        Conference's Regional playoff has crowned its champion (the bracket is
        strictly sequential), and creating the row up-front is what lets the
        drain loops cache ``tournaments_for_phase`` once and still pick the
        bracket up when it is seeded mid-drain.

        Two existing behaviours make the unseeded row safe with no engine
        change: ``_tournament_phase_complete`` requires every Tournament be
        ``"completed"``, and ``"setup" != "completed"``, so the phase already
        refuses to advance; and ``find_next_playable_node()`` returns ``None``
        on a node-less bracket, so both drain loops skip it harmlessly.

        Returns ``None`` — creating no row at all — for a Conference that sends
        fewer than 3 qualifiers (8 Teams or fewer), and for a Conference that
        already has its Last-chance row (idempotence).
        """
        from .worlds import LAST_CHANCE_FIELD_SIZE, qualifier_count_for_size

        size = len(conference.starting_team_ids_json or [])
        if qualifier_count_for_size(size) < 3:
            return None
        if phase.regional_tournaments.filter(
            conference=conference, qualifier_stage="last_chance"
        ).exists():
            return None
        # CONF-03 — the Last-chance field is ALWAYS exactly
        # ``LAST_CHANCE_FIELD_SIZE`` (4) Teams, so a phase format whose advancer
        # counts need more participants than that cannot be honoured. Only
        # ``round_robin_double_elim`` can express such a shape: five of its six
        # valid combos (4/2, 8/0, 8/4, 16/0, 16/8) exceed a 4-Team field, and
        # ``lock_and_build`` would raise ``ValidationError("wb_advancers
        # exceeds participant count.")`` at SEEDING time — inside the atomic
        # ``seed_pending_last_chance_brackets``, uncaught at all four hook
        # sites, and re-raised on every retry, so the phase could never
        # complete. Fall back to a plain single-elimination knockout, which is
        # always valid for exactly 4 Teams. Every other format (single- and
        # double-elimination, round_robin, swiss — 4 is even) fits a 4-Team
        # field as-is and is copied through unchanged.
        fmt = phase.tournament_format
        wb = phase.wb_advancers
        lb = phase.lb_advancers
        if fmt == "round_robin_double_elim" and (
            wb > LAST_CHANCE_FIELD_SIZE or wb + lb > LAST_CHANCE_FIELD_SIZE
        ):
            fmt = "single_elimination"
            wb = 0
            lb = 0
        return Tournament.objects.create(
            name=f"{self.name} — {conference.name} Last Chance Qualifier",
            format=fmt,
            team_assembly="preset",
            state="setup",
            final_series_length=phase.final_series_length,
            semifinal_series_length=phase.semifinal_series_length,
            quarterfinal_series_length=phase.quarterfinal_series_length,
            earlier_series_length=phase.earlier_series_length,
            wb_advancers=wb,
            lb_advancers=lb,
            swiss_rounds=phase.swiss_rounds,
            season_phase=phase,
            conference=conference,
            qualifier_stage="last_chance",
            # UX-01 — an embedded Tournament inherits its League's **Manager**
            # (ADR-0038 §2.3): it is still its own Ownership root, so the
            # invariant is preserved by propagation at creation, not by
            # treating ``season_phase`` as an ownership parent.
            manager=self.league.manager,
        )

    @transaction.atomic
    def seed_pending_last_chance_brackets(self, phase) -> int:
        """CONF-03 — seed every Last-chance bracket of ``phase`` that is ready.

        The public seeding seam (ADR-0036). A Last-chance bracket becomes
        seedable the moment its Conference's Regional playoff has a
        ``champion``: its field is the 4 highest-ranked Teams of that
        Conference's regular-season Standings that are NOT already qualified —
        excluding both the Conference champion and the tier-2 regular-season
        qualifier.

        Called from FOUR sites, all with seed-then-continue semantics:
        ``play_playoffs_task``, ``play_season_task``'s ``_drain_one_stage``,
        ``league_play_services.play_single_round`` and
        ``activate_pending_tournament_phase`` (the recovery hook).

        IDEMPOTENT: returns the number of brackets seeded THIS call, ``0`` when
        none were ready, and ``0`` on every call after everything is seeded.
        """
        from .worlds import first_unqualified, last_chance_field

        if phase is None or phase.pk is None or phase.phase_type != "tournament":
            return 0
        candidates = (
            phase.regional_tournaments.filter(
                qualifier_stage="last_chance", state="setup"
            )
            .select_related("conference")
            .order_by("conference__ordinal", "id")
        )
        seeded = 0
        for candidate in candidates:
            conference = candidate.conference
            # §3.2 read rule — a Regional playoff is any Conference-scoped row
            # that is NOT ``last_chance``, so an un-backfilled CONF-02 row with
            # ``qualifier_stage == ""`` still resolves here.
            regional = (
                phase.regional_tournaments.filter(conference=conference)
                .exclude(qualifier_stage="last_chance")
                .first()
            )
            if regional is None or regional.champion_id is None:
                continue  # not ready yet — leave it unseeded
            rows = self._final_standings_for_phase(
                self._preceding_phase(phase), conference=conference
            )
            ranked = [row.team_id for row in rows]
            qualified = {regional.champion_id}
            regular_season_qualifier = first_unqualified(ranked, qualified)
            if regular_season_qualifier is not None:
                qualified.add(regular_season_qualifier)
            field = last_chance_field(ranked, qualified)
            if len(field) < MIN_BRACKET_PARTICIPANTS:
                # UNREACHABLE for a Conference of 9+ (at least 9 - 2 = 7 Teams
                # are always unqualified). It exists only so admin-mangled data
                # cannot brick a Season: the row has no participants and no
                # nodes, so the delete is clean, and removing it lets the phase
                # finish instead of deadlocking on a bracket that can never be
                # built. A deleted instance left in a caller's cached
                # ``tournaments_for_phase`` list is harmless — ``nodes``
                # re-queries and returns empty.
                candidate.delete()
                continue
            for position, team_id in enumerate(field):
                TournamentParticipant.objects.create(
                    tournament=candidate,
                    team_id=team_id,
                    seed=position + 1,
                )
            candidate.lock_and_build()
            seeded += 1
        return seeded

    def worlds_qualifiers(self) -> "list[WorldsQualifier]":
        """CONF-03 — the Worlds field of this Season, derived on demand.

        ADR-0036. Each Conference of the FINAL ``tournament`` phase sends 1, 2
        or 3 qualifiers as a function of its ACTIVATION-SNAPSHOT size
        (``starting_team_ids_json`` — never the bracket's participant count,
        never affected by ``tournament_cut``). Slot provenance, in tier order:
        the Conference champion; the best regular-season Standings finisher not
        already qualified; the Last-chance qualifier bracket's winner.

        The union is ordered TIER FIRST, then by regular-season RATE within the
        tier (``order_worlds_qualifiers``). **Nothing is persisted** — not the
        field, not the seeds, and ``Season.champion_team`` stays NULL for a
        >= 2-Conference Season. This slice crowns nothing.

        READINESS — "empty list = not ready", never a partial list. Returns
        ``[]`` the moment ANY required bracket of the final tournament phase is
        missing its ``champion``, when the phase has not been built at all, and
        for a Season with 0 or 1 Conference (whose season-ending playoff crowns
        the Season champion directly, with no Worlds). CONF-04 builds the Worlds
        bracket straight off this list, and a partial list is
        indistinguishable from a complete one at the call site.
        """
        from .worlds import (
            PROVENANCE_CHAMPION,
            PROVENANCE_LAST_CHANCE,
            PROVENANCE_REGULAR_SEASON,
            QUALIFIER_TIER_CHAMPION,
            QUALIFIER_TIER_LAST_CHANCE,
            QUALIFIER_TIER_REGULAR_SEASON,
            WorldsQualifier,
            first_unqualified,
            order_worlds_qualifiers,
            qualifier_count_for_size,
        )

        conferences = self.ordered_conferences()
        if len(conferences) < 2:
            return []
        phase = self._final_tournament_phase()
        if phase is None:
            return []
        prior = self._preceding_phase(phase)
        # Computed ONCE, before the loop — never per Conference. This is the
        # discriminator between "this Conference is too small for a bracket"
        # and "the tournament phase has not been built at all".
        phase_built = phase.regional_tournaments.exists()

        # (team_id, conference, tier, provenance, StandingsRow | None)
        slots: list[tuple] = []
        for conference in conferences:
            rows = self._final_standings_for_phase(prior, conference=conference)
            row_by_team = {row.team_id: row for row in rows}
            ranked = [row.team_id for row in rows]
            count = qualifier_count_for_size(
                len(conference.starting_team_ids_json or [])
            )
            if count == 0:
                continue
            # §3.2 read rule — everything Conference-scoped that is not
            # ``last_chance`` is the Regional playoff, including an
            # un-backfilled CONF-02 row.
            regional = (
                phase.regional_tournaments.filter(conference=conference)
                .exclude(qualifier_stage="last_chance")
                .first()
            )
            qualified: set[int] = set()
            conference_slots: list[tuple[int, int, str]] = []
            # Tier 1 — THREE branches, in exactly this order. A bare
            # ``regional is None`` is NOT the fallback predicate: it is also
            # true mid-regular-season, before the phase has been built, and
            # firing the fallback there would emit a complete, plausible-looking
            # Worlds field before a single playoff Match had been played.
            if regional is not None:
                if regional.champion_id is None:
                    return []  # not ready
                conference_slots.append(
                    (regional.champion_id, QUALIFIER_TIER_CHAMPION, PROVENANCE_CHAMPION)
                )
                qualified.add(regional.champion_id)
            elif not phase_built:
                # Qualification has not merely stalled — it has not STARTED.
                return []
            else:
                # The genuine no-Regional-playoff fallback: a Conference below
                # MIN_BRACKET_PARTICIPANTS, or one truncated below it by
                # ``tournament_cut``. It still sends exactly one qualifier —
                # its Standings rank 1 — as a REGULAR-SEASON provenance that
                # nonetheless seeds in the CHAMPION tier. No Conference is ever
                # unrepresented at Worlds.
                if not ranked:
                    continue
                conference_slots.append(
                    (ranked[0], QUALIFIER_TIER_CHAMPION, PROVENANCE_REGULAR_SEASON)
                )
                qualified.add(ranked[0])
            if count >= 2:
                regular_season_qualifier = first_unqualified(ranked, qualified)
                if regular_season_qualifier is not None:
                    conference_slots.append(
                        (
                            regular_season_qualifier,
                            QUALIFIER_TIER_REGULAR_SEASON,
                            PROVENANCE_REGULAR_SEASON,
                        )
                    )
                    qualified.add(regular_season_qualifier)
            if count >= 3:
                last_chance = phase.regional_tournaments.filter(
                    conference=conference, qualifier_stage="last_chance"
                ).first()
                if last_chance is None or last_chance.champion_id is None:
                    return []  # not ready
                conference_slots.append(
                    (
                        last_chance.champion_id,
                        QUALIFIER_TIER_LAST_CHANCE,
                        PROVENANCE_LAST_CHANCE,
                    )
                )
            for team_id, tier, provenance in conference_slots:
                slots.append(
                    (team_id, conference, tier, provenance, row_by_team.get(team_id))
                )

        # One bulk name fetch for the whole field. Tolerant ``id__in``, mirroring
        # ``_final_standings_for_phase``: a deleted Team id simply drops out.
        teams_by_id = Team.objects.filter(id__in=[slot[0] for slot in slots]).in_bulk()
        collected = []
        for team_id, conference, tier, provenance, row in slots:
            team = teams_by_id.get(team_id)
            if team is None:
                continue
            collected.append(
                WorldsQualifier(
                    team_id=team_id,
                    team_name=team.name,
                    conference_id=conference.id,
                    conference_name=conference.name,
                    tier=tier,
                    provenance=provenance,
                    matches_played=row.matches_played if row is not None else 0,
                    league_points=row.league_points if row is not None else 0,
                    round_wins=row.round_wins if row is not None else 0,
                    total_score=row.total_score if row is not None else 0,
                )
            )
        return order_worlds_qualifiers(collected)

    def tournaments_for_phase(self, phase) -> "list[Tournament]":
        """CONF-02 — the Tournament(s) of ``phase``: the ONE caller seam.

        Every drain caller and the Playoffs screen goes through here; nobody
        re-implements the "regional else single" fallback.

        * a non-persisted (implicit fallback) or non-``tournament`` phase ⇒ ``[]``
        * regional first — ``phase.regional_tournaments`` in Conference-ordinal
          order (``id`` the deterministic tiebreak), so the N brackets always
          present, drain and render in the Conferences' declared display order
        * else the Season-wide embed ``[phase.tournament]``, or ``[]`` when the
          phase has not been built yet.

        Returns a plain ``list`` (not a queryset) so callers can iterate it
        repeatedly without re-querying.
        """
        if phase.pk is None:
            return []
        if phase.phase_type != "tournament":
            return []
        regional = list(
            phase.regional_tournaments.select_related("conference").order_by(
                "conference__ordinal", "id"
            )
        )
        if regional:
            return regional
        return [phase.tournament] if phase.tournament_id is not None else []

    def _final_tournament_phase(self) -> "SeasonPhase | None":
        """CONF-03 — the highest-ordinal NON-``worlds`` ``tournament`` phase.

        Only this phase drives Worlds qualification and gets Last-chance
        brackets (ADR-0036); a mid-season ``tournament`` phase still builds its
        regional brackets exactly as CONF-02 does. ``ordered_phases()`` is in
        ordinal order (``SeasonPhase.Meta.ordering``), so the last match wins.
        A non-persisted implicit fallback phase is never returned — it is
        always ``round_robin``.

        CONF-04 — post-narrowing this means "the final NON-Worlds tournament
        phase", i.e. the Regional-playoff phase (ADR-0037). Both callers
        (``worlds_qualifiers`` and the Last-chance build gate in
        ``activate_pending_tournament_phase``) want exactly that. Use
        ``_worlds_phase()`` to reach the Worlds phase, and
        ``ordered_phases()[-1]`` where "the last phase" is meant —
        ``complete_if_finished`` does the latter and is deliberately unchanged.
        """
        final = None
        for phase in self.ordered_phases():
            if phase.pk is None:
                continue
            # CONF-04 — the Worlds phase is a tournament phase, but it is NOT the
            # phase qualification reads from (ADR-0037). Without this skip,
            # ``worlds_qualifiers()`` would read the Worlds phase's OWN bracket —
            # empty before the build, and self-referential after it.
            if phase.tournament_mode == "worlds":
                continue
            if phase.phase_type == "tournament":
                final = phase
        return final

    def _worlds_phase(self) -> "SeasonPhase | None":
        """CONF-04 — this Season's derived Worlds phase, or ``None`` (ADR-0037).

        The ONE resolver. ``_ensure_worlds_phase``, ``build_pending_worlds_bracket``
        and the owner-mood classifier all go through it, so nobody re-implements
        the ``tournament_mode == "worlds"`` scan. A non-persisted implicit
        fallback phase is never returned — it is always ``round_robin``.

        At most one Worlds phase can exist per Season (``_ensure_worlds_phase``
        is idempotent and the next-Season rollover skips the row), so the first
        match is the only match.
        """
        for phase in self.ordered_phases():
            if phase.pk is not None and phase.tournament_mode == "worlds":
                return phase
        return None

    def _ensure_worlds_phase(self) -> "SeasonPhase | None":
        """CONF-04 — derive this Season's Worlds phase, idempotently (ADR-0037).

        Returns the Worlds phase — the row created on THIS call or the
        pre-existing one — and ``None`` when the Season is not eligible for one.
        ``activate_pending_tournament_phase`` uses that return to skip the build
        entirely (it runs after every simulated Round, so the saved queries
        matter); ``start_season`` discards it.

        Creates nothing unless ALL THREE hold:

        1. the Season has >= 2 Conferences;
        2. at least one PERSISTED ``tournament`` phase that is not itself
           ``worlds`` exists (the Regional-playoff phase Worlds follows);
        3. no Worlds phase exists yet.

        The phase is DERIVED, NEVER AUTHORED: there is no composer wire token
        and no UI control for it. Every input it reads is frozen at activation
        (the Conference snapshots and the phase composition), which is what lets
        ``activate_pending_tournament_phase`` call it as a RECOVERY hook and
        produce the identical row for a Season that was already active when this
        slice shipped — no ``RunPython``, no backfill (ADR-0004).

        Every column is passed EXPLICITLY so the row cannot drift if a model
        default later changes.
        """
        if len(self.ordered_conferences()) < 2:
            return None
        # ONE evaluation of the phase rows, reused by both the gate and the
        # ordinal below (it was two round-trips).
        persisted_phases = list(self.phases.all())
        if not any(
            phase.phase_type == "tournament" and phase.tournament_mode != "worlds"
            for phase in persisted_phases
        ):
            return None
        existing = self._worlds_phase()
        if existing is not None:
            return existing
        # The gate above guarantees at least one persisted row, so ``max`` never
        # sees an empty sequence, and ``max + 1`` always respects the
        # ``uniq_season_phase_ordinal`` UniqueConstraint.
        ordinal = max(phase.ordinal for phase in persisted_phases) + 1
        return SeasonPhase.objects.create(
            season=self,
            ordinal=ordinal,
            # NOT a new phase_type — every ``phase_type == "tournament"`` site
            # (completion, activation, both drain loops, the Playoffs screen and
            # the dashboard helper) carries the Worlds phase for free.
            phase_type="tournament",
            schedule_format=None,  # a tournament phase contributes no fixtures
            tournament=None,  # the forward embed, filled by the build seam
            tournament_mode="worlds",
            tournament_format="single_elimination",
            tournament_cut=0,  # never cut the Worlds field
            final_series_length=1,
            semifinal_series_length=1,
            quarterfinal_series_length=1,
            earlier_series_length=1,
            wb_advancers=0,
            lb_advancers=0,
            swiss_rounds=0,
        )

    @transaction.atomic
    def build_pending_worlds_bracket(self) -> bool:
        """CONF-04 — build the Worlds bracket when it is ready (ADR-0037).

        The public build seam, called from these hook sites with the same
        do-it-if-ready semantics CONF-03 gave ``seed_pending_last_chance_brackets``:
        ``play_playoffs_task``, ``play_season_task``'s ``_drain_one_stage``,
        ``league_play_services``' ``play_playoffs_run``, ``play_week`` and
        ``play_single_round``, and ``activate_pending_tournament_phase`` (the
        recovery hook).

        Returns ``True`` IFF it built the bracket on THIS call; ``False`` in
        every other case — no Worlds phase, already built, the Regional-playoff
        phase not yet complete, or qualification not yet resolved. IDEMPOTENT:
        the second call always returns ``False``. (Note the return type differs
        from ``seed_pending_last_chance_brackets``, which returns an ``int``;
        the two are deliberately NOT harmonised.)

        The row it creates is structurally identical to the closing playoff of a
        flat 0/1-Conference Season — both CONF-02 linkage columns NULL and
        ``qualifier_stage`` at its ``""`` default — which is precisely what makes
        ``tournaments_for_phase``, ``_tournament_phase_complete`` and
        ``_stamp_champion_for_final_phase`` crown the Season champion with NO
        edit to any of them.

        The whole method is atomic (a savepoint when nested inside an
        already-atomic caller), so a failure part-way through leaves NO partial
        Worlds bracket and the next hook-site call retries cleanly.
        """
        phase = self._worlds_phase()
        if phase is None:
            return False
        if phase.tournament_id is not None:
            return False  # already built
        prior = self._preceding_phase(phase)
        if prior is None or not self._phase_complete(prior):
            return False
        qualifiers = self.worlds_qualifiers()
        if len(qualifiers) < 2:
            # The ``>= 2`` half of this guard is DEFENSIVE, not a live branch: a
            # legitimate >= 2-Conference Season always sends at least one
            # qualifier per Conference (CONF-03 — no Conference is ever
            # unrepresented), so M >= 2 by construction. It exists so
            # admin-mangled data — a Conference snapshot emptied after
            # activation, say — cannot reach ``lock_and_build`` with a
            # one-participant field. Do not delete it because it "cannot happen".
            return False
        tournament = Tournament.objects.create(
            # No em-dash and no Conference qualifier — mirrors the flat
            # ``f"{self.name} Playoffs"`` shape.
            name=f"{self.name} Worlds",
            format="single_elimination",
            team_assembly="preset",
            state="setup",
            final_series_length=phase.final_series_length,
            semifinal_series_length=phase.semifinal_series_length,
            quarterfinal_series_length=phase.quarterfinal_series_length,
            earlier_series_length=phase.earlier_series_length,
            wb_advancers=phase.wb_advancers,
            lb_advancers=phase.lb_advancers,
            swiss_rounds=phase.swiss_rounds,
            # UX-01 — an embedded Tournament inherits its League's **Manager**
            # (ADR-0038 §2.3): it is still its own Ownership root, so the
            # invariant is preserved by propagation at creation, not by
            # treating ``season_phase`` as an ownership parent.
            manager=self.league.manager,
            # ``season_phase``, ``conference`` and ``qualifier_stage`` are
            # DELIBERATELY NOT PASSED: the Worlds row is Season-wide, not a
            # regional one, so it must never appear in any
            # ``phase.regional_tournaments`` queryset, and CONF-03's read rule
            # (every read tests only ``== "last_chance"``) stays intact.
        )
        for qualifier in qualifiers:
            # ``seed=qualifier.seed``, NOT ``position + 1``:
            # ``worlds_qualifiers()`` returns the field already ordered and
            # already stamped 1..M by ``order_worlds_qualifiers``. The enumerate
            # index would silently agree today and break the instant anything
            # filters or re-orders the list.
            TournamentParticipant.objects.create(
                tournament=tournament,
                team_id=qualifier.team_id,
                seed=qualifier.seed,
            )
        # ``minimum=2`` is the ONLY non-default use of the CONF-04 bracket floor
        # (ADR-0037): two Conferences of 2-4 Teams send one qualifier apiece, and
        # an 8-Team, 2-Conference League is exactly what the create form produces
        # by default. The pure builder is already correct below four.
        tournament.lock_and_build(minimum=2)
        phase.tournament = tournament
        phase.save(update_fields=["tournament"])
        return True

    def _seed_order_for_phase(self, phase, conference=None) -> list[int]:
        """LG-02-Part2c-3c — the seeded team-id order for a tournament phase.

        Branches on ``phase.tournament_mode``:

        * ``standings`` — rank order of the preceding phase's final standings
          (``_final_standings_for_phase(prior)``; ``prior`` is non-None per the
          gate in the caller). Byte-identical to today's ``rows`` ordering.
        * ``strength`` — ``bracket.default_seed_order`` of ``(team_id,
          mean_overall_rating)`` for every snapshot team (mean DESC, team_id
          ASC tiebreak). Mean of an empty active-players list ⇒ ``0.0``.
        * ``unseeded`` — a fresh ``random.Random()`` shuffle of the snapshot
          team ids (NON-deterministic; NOT the SIM-07 seed chain).

        CONF-02 — the additive ``conference`` parameter scopes ALL THREE modes
        to one Conference (ADR-0035): ``standings`` seeds from that Conference's
        Standings, ``strength`` ranks that Conference's snapshot teams, and
        ``unseeded`` shuffles them. ``conference is None`` is byte-identical to
        the pre-CONF-02 Season-wide order. ``prior`` is Conference-agnostic —
        phases are a Season-level axis, Conferences are orthogonal.
        """
        if phase.tournament_mode == "standings":
            prior = self._preceding_phase(phase)
            rows = self._final_standings_for_phase(prior, conference=conference)
            return [row.team_id for row in rows]

        if conference is not None:
            team_ids = list(conference.starting_team_ids_json or [])
        else:
            team_ids = self.starting_team_ids_json or []

        if phase.tournament_mode == "strength":
            from .bracket import default_seed_order

            # Bulk-load the snapshot teams with their slot Players in one query
            # (mirrors ``_final_standings_for_phase``'s tolerant ``id__in`` —
            # an admin-deleted snapshot id simply drops out, no DoesNotExist).
            teams_by_id = (
                Team.objects.filter(id__in=team_ids)
                .select_related(
                    "slot_commander",
                    "slot_heavy",
                    "slot_scout_1",
                    "slot_scout_2",
                    "slot_medic",
                    "slot_ammo",
                )
                .in_bulk()
            )
            team_ratings: list[tuple[int, float]] = []
            for team_id in team_ids:
                team = teams_by_id.get(team_id)
                if team is None:
                    continue
                players = team.active_players
                if players:
                    mean_overall = sum(p.overall_rating for p in players) / len(players)
                else:
                    mean_overall = 0.0
                team_ratings.append((team_id, mean_overall))
            return default_seed_order(team_ratings)

        if phase.tournament_mode == "unseeded":
            import random

            order = list(team_ids)
            random.Random().shuffle(order)
            return order

        return []

    def _stamp_champion_for_final_phase(self, final_phase) -> None:
        """Stamp the Season champion from the FINAL phase's type.

        Tournament final phase ⇒ ``phase.tournament.champion`` (defensive
        ``None`` guard never blocks in practice — the engine stamps the
        champion together with ``state="completed"``). Round-robin (or the
        implicit fallback) final phase ⇒ ``compute_standings(...)[0]`` — the
        same logic the old ``_stamp_champion`` carried.
        """
        if final_phase.phase_type == "tournament":
            regional = list(final_phase.regional_tournaments.all())
            if regional:
                # CONF-02 — a Regional playoff crowns a Conference champion, NOT
                # a Season champion (ADR-0035). ``champion_team`` stays NULL
                # until Worlds, exactly as CONF-01 already leaves it for a
                # multi-Conference RR-final Season. The ``champion_id is None``
                # guard mirrors the single-bracket guard below and never blocks
                # in practice (the engine stamps ``champion`` together with
                # ``state="completed"``).
                if any(t.champion_id is None for t in regional):
                    return
                self.state = "completed"
                self.save()
                return
            champion = final_phase.tournament.champion
            if champion is None:
                return
            self.state = "completed"
            self.champion_team = champion
            self.save()
            return
        # CONF-01 — a multi-Conference RR-final Season completes when every
        # Conference's round-robin finishes, but leaves ``champion_team`` NULL:
        # there is no legitimate cross-Conference champion until the (deferred)
        # Worlds qualification/tournament slice. The Season still flips to
        # ``completed`` so the cursor / dashboard read "completed". A
        # 0/1-Conference Season is unchanged.
        if self.conferences.count() >= 2:
            self.state = "completed"
            self.save()
            return
        rows = self._final_standings_for_phase(final_phase)
        if not rows:
            return
        self.state = "completed"
        self.champion_team = Team.objects.get(pk=rows[0].team_id)
        self.save()

    def _is_finished(self) -> bool:
        """True iff every fixture in this Season has a persisted GameRound.

        Side-agnostic match on ``frozenset({team_red_id, team_blue_id})``
        + ``round_number``. Returns False on degenerate inputs
        (snapshot < 2 team ids) so a malformed active Season never
        auto-completes.

        LG-02-Part2a — the fixture list is now sourced through the
        ``scheduled_fixtures()`` chokepoint (which applies the same
        draft-vs-snapshot ``team_ids`` rule and the ``< 2``-team empty
        guard). A phase-less Season produces the identical fixture list
        via the implicit ``round_robin`` fallback, so behaviour is
        unchanged.
        """
        fixtures = self.scheduled_fixtures()
        if not fixtures:
            return False

        rounds_qs = GameRound.objects.filter(match__season=self).select_related("match")
        # LG-02-Part2c-3a: the played-keys gain ``leg`` (from ``gr.match.leg``);
        # for a phase-less / single-RR Season every leg == 1 ⇒ byte-identical.
        played_keys: set[tuple[frozenset[int], int, int]] = set()
        for game_round in rounds_qs:
            match = game_round.match
            if match is None or match.team_red_id is None or match.team_blue_id is None:
                continue
            played_keys.add(
                (
                    frozenset({match.team_red_id, match.team_blue_id}),
                    game_round.round_number,
                    match.leg,
                )
            )

        for fixture in fixtures:
            key = (
                frozenset({fixture.team_a_id, fixture.team_b_id}),
                fixture.round_number,
                fixture.leg,
            )
            if key not in played_keys:
                return False
        return True

    # ------------------------------------------------------------------
    # LG-02-Part2a — SeasonPhase chokepoint (read-only pure derivations)
    # ------------------------------------------------------------------

    def _implicit_phase(self) -> "SeasonPhase":
        """Build the UNSAVED implicit ``round_robin`` fallback phase.

        Returns a real ``SeasonPhase`` instance constructed with NO
        ``.save()`` (so ``pk is None``). Used by ``ordered_phases()`` for
        a Season with zero persisted phase rows so a phase-less Season is
        indistinguishable downstream from a Season carrying one explicit
        ``round_robin`` phase.
        """
        return SeasonPhase(season=self, ordinal=1, phase_type="round_robin")

    def ordered_phases(self) -> list["SeasonPhase"]:
        """Return this Season's phases in ordinal order.

        When the Season has >= 1 persisted ``SeasonPhase`` row, returns
        ``list(self.phases.all())`` (``Meta.ordering = ["ordinal"]``
        guarantees ordinal order). When the Season has ZERO rows, returns
        a one-element list holding a SINGLE UNSAVED implicit fallback
        phase (``pk is None``) so a phase-less Season is indistinguishable
        downstream from a Season with one explicit ``round_robin`` phase.
        """
        persisted = list(self.phases.all())
        if persisted:
            return persisted
        return [self._implicit_phase()]

    def _scheduled_team_ids(self) -> list[int]:
        """Resolve the enrolled team-id list for schedule generation.

        LG-02-Part2c-2 — extracted from the old inline ``scheduled_fixtures``
        rule so both ``scheduled_fixtures_by_phase`` and ``_fixtures_for_phase``
        read one source. Behaviour byte-identical: draft Season ⇒ sorted live
        M2M; active/completed Season ⇒ ``starting_team_ids_json``.
        """
        if self.state == "draft":
            return sorted(t.id for t in self.teams.all())
        return list(self.starting_team_ids_json or [])

    # ------------------------------------------------------------------
    # CONF-01 — Conference partition helpers (read-only pure derivations)
    # ------------------------------------------------------------------

    def ordered_conferences(self) -> "list[Conference]":
        """Return this Season's Conferences in ordinal order (``[]`` when none).

        ``Conference.Meta.ordering = ["ordinal"]`` guarantees ordinal order.
        """
        return list(self.conferences.all())

    def _scheduled_conference_partitions(
        self,
    ) -> "list[tuple[Conference | None, list[int]]]":
        """The per-Conference team-id partitions used for scheduling.

        CONF-01 — mirrors ``_scheduled_team_ids``'s draft-vs-snapshot rule, per
        Conference:

        * **Zero Conferences** ⇒ ``[(None, self._scheduled_team_ids())]`` (one
          implicit all-Teams partition — byte-identical to a flat Season).
        * **>= 1 Conference** ⇒ one ``(conf, ids)`` per ``ordered_conferences()``;
          ``ids`` is, for a **draft** Season, ``sorted(t.id for t in
          conf.teams.all())`` intersected with ``_scheduled_team_ids()``; for an
          **active/completed** Season, ``list(conf.starting_team_ids_json or [])``.
        """
        confs = self.ordered_conferences()
        if not confs:
            return [(None, self._scheduled_team_ids())]

        partitions: list[tuple["Conference | None", list[int]]] = []
        if self.state == "draft":
            scheduled = set(self._scheduled_team_ids())
            for conf in confs:
                ids = sorted(t.id for t in conf.teams.all() if t.id in scheduled)
                partitions.append((conf, ids))
        else:
            for conf in confs:
                partitions.append((conf, list(conf.starting_team_ids_json or [])))
        return partitions

    def conference_by_team_id(self) -> "dict[int, Conference]":
        """Map ``{team_id: Conference}`` for every team in every Conference.

        CONF-01 — draft live M2M / active snapshot, matching
        ``_scheduled_conference_partitions``. Empty dict for a zero-Conference
        Season. Used by the play loop to stamp ``Match.conference``.
        """
        result: dict[int, "Conference"] = {}
        for conf, ids in self._scheduled_conference_partitions():
            if conf is None:
                continue
            for team_id in ids:
                result[team_id] = conf
        return result

    def scheduled_fixtures_by_phase(
        self,
    ) -> "list[tuple[SeasonPhase, list[ScheduleFixture]]]":
        """Return per-phase fixture lists with global-continuous matchday offset.

        LG-02-Part2c-2 — one ``(phase, fixtures)`` tuple per ``round_robin``
        phase in ordinal order (tournament phases contribute NO fixtures —
        they are drained via the bracket, not ``generate_schedule``). Phase k's
        fixtures are offset by the SUM of all prior RR phases' matchday spans
        so the whole season is one monotonic 1..N matchday calendar. Each
        fixture is a NEW ``ScheduleFixture`` with
        ``matchday = original_matchday + offset`` (round_number / team ids /
        leg unchanged).

        CONF-01 — within each RR phase a SEPARATE round-robin is generated per
        Conference partition (``_scheduled_conference_partitions``) and overlaid
        on the SHARED matchday calendar (the **parallel-overlay** rule): every
        Conference keeps its own ``1..span`` numbering on the same phase offset,
        the phase's fixtures are the CONCATENATION of all partitions' offset
        fixtures, and the phase span (added to the next phase's offset) is the
        MAX over partitions of each partition's un-offset span. A partition with
        ``< 2`` teams contributes nothing and does not raise. A zero-Conference
        Season has one ``(None, all ids)`` partition ⇒ byte-identical output.
        Returns ``[]`` when no RR phase produces any fixtures.
        """
        from .schedule_generator import ScheduleFixture, generate_schedule

        partitions = self._scheduled_conference_partitions()

        result: list[tuple["SeasonPhase", list[ScheduleFixture]]] = []
        offset = 0
        for phase in self.ordered_phases():
            if phase.phase_type != "round_robin":
                continue
            fmt = phase.schedule_format or self.schedule_format
            phase_fixtures: list[ScheduleFixture] = []
            phase_span = 0
            for _conf, conf_ids in partitions:
                if len(conf_ids) < 2:
                    continue
                base = generate_schedule(conf_ids, fmt)
                if not base:
                    continue
                phase_fixtures.extend(
                    ScheduleFixture(
                        matchday=f.matchday + offset,
                        round_number=f.round_number,
                        team_a_id=f.team_a_id,
                        team_b_id=f.team_b_id,
                        # LG-02-Part2c-3a: carry leg through the offset
                        # re-construction so leg-2 fixtures don't collapse to
                        # leg-1.
                        leg=f.leg,
                    )
                    for f in base
                )
                phase_span = max(phase_span, max(f.matchday for f in base))
            if not phase_fixtures:
                continue
            result.append((phase, phase_fixtures))
            offset += phase_span
        return result

    def scheduled_fixtures(self) -> list["ScheduleFixture"]:
        """Flat fixture list for this Season's schedule.

        LG-02-Part2c-2 — now the concatenation of every RR phase's OFFSET
        fixtures (``scheduled_fixtures_by_phase``), so the matchday numbering
        is global-continuous across multi-RR. For a single-RR-phase (or
        phase-less) Season the output is byte-identical to before (one phase,
        offset 0). NO matchday offsetting beyond what
        ``scheduled_fixtures_by_phase`` applies.

        Returns ``[]`` when fewer than 2 teams are enrolled (mirrors the guard
        at every existing call site) — never raises.
        """
        flat: list["ScheduleFixture"] = []
        for _phase, fixtures in self.scheduled_fixtures_by_phase():
            flat.extend(fixtures)
        return flat

    def _phase_barrier_ordinal(self) -> "int | None":
        """LG-02-Part2c-3c / LG-07a — the ordinal of the first INCOMPLETE non-RR
        play-loop barrier phase (``tournament`` OR ``member_night``), or
        ``None`` when none is incomplete.

        Walks ``ordered_phases()``; the barrier halts the RR loop so a
        mid-season bracket OR member night drains through the existing playoff /
        member-night views before later RR phases play.
        """
        for phase in self.ordered_phases():
            if phase.phase_type in ("tournament", "member_night") and not (
                self._phase_complete(phase)
            ):
                return phase.ordinal
        return None

    def playable_fixtures_by_phase(
        self,
    ) -> "list[tuple[SeasonPhase, list[ScheduleFixture]]]":
        """LG-02-Part2c-3c — by-phase RR fixtures up to the tournament barrier.

        ``scheduled_fixtures_by_phase()`` filtered to RR phases whose ``ordinal``
        is strictly LESS than the first incomplete ``tournament`` phase's
        ordinal. When no tournament phase is incomplete, returns ALL RR phases
        (the full ``scheduled_fixtures_by_phase()`` output).
        """
        barrier = self._phase_barrier_ordinal()
        by_phase = self.scheduled_fixtures_by_phase()
        if barrier is None:
            return by_phase
        return [
            (phase, fixtures) for phase, fixtures in by_phase if phase.ordinal < barrier
        ]


class Conference(models.Model):
    """CONF-01 — a named Season-level partition of a Season's enrolled Teams
    into a disjoint competitive group (ADR-0034).

    A Season has ZERO Conferences (the default — one implicit all-Teams group,
    byte-identical to a flat single-table Season) or TWO OR MORE (each a
    disjoint subset). Conferences play **intra-Conference only** during the
    regular season; the schedule generates one round-robin per Conference and
    overlays them on the shared Matchday calendar.
    """

    season = models.ForeignKey(
        "matches.Season", on_delete=models.CASCADE, related_name="conferences"
    )
    name = models.CharField(max_length=100)
    ordinal = models.PositiveSmallIntegerField()  # 1-based display order
    teams = models.ManyToManyField("teams.Team", related_name="conferences")
    # Activation snapshot of this Conference's team ids (sorted asc), mirroring
    # Season.starting_team_ids_json. None pre-activation; written by
    # Season.start_season().
    starting_team_ids_json = models.JSONField(null=True, blank=True, default=None)
    # CONF-06 — author-ordered per-Conference arena-map rotation (live) + its
    # activation snapshot. Read by the ``rotate_by_conference`` map mode;
    # author order is PRESERVED (NOT id-sorted) in both, since the matchday
    # index keys directly into the ordered list. The order-preserving twin of
    # the Season-level SUB-01 pair, one level down on the partition.
    map_rotation_ids_json = models.JSONField(null=True, blank=True, default=None)
    starting_map_rotation_ids_json = models.JSONField(
        null=True, blank=True, default=None
    )

    class Meta:
        ordering = ["ordinal"]
        constraints = [
            models.UniqueConstraint(
                fields=["season", "ordinal"],
                name="uniq_season_conference_ordinal",
            )
        ]

    def __str__(self) -> str:
        return f"{self.season} — {self.name}"  # em-dash U+2014


class PlayerSeasonRating(models.Model):
    """LG-04 — an immutable per-Season snapshot of a Player's 19 stat ratings,
    age, and overall rating at the start of a Season (a baseline row at
    league_create, a developed row at each next_season rollover).

    Read-only audit trail: the live ``teams.Player`` stat fields remain the
    Simulator's source of truth; these rows are never read back by the engine.
    ``potential`` is reserved (always NULL until LG-05).
    """

    player = models.ForeignKey(
        Player,
        on_delete=models.CASCADE,
        related_name="season_ratings",
    )
    season = models.ForeignKey(
        "matches.Season",
        on_delete=models.CASCADE,
        related_name="player_ratings",
    )

    # Snapshot of the player's age at the time this row was written.
    age = models.IntegerField(null=True, blank=True)

    # Snapshot of all 19 stat ints — same names + the capital-O quirk as Player.
    player_awareness = models.IntegerField()
    game_awareness = models.IntegerField()
    resource_awareness = models.IntegerField()
    decision_making = models.IntegerField()
    positioning = models.IntegerField()
    stamina = models.IntegerField()
    speed = models.IntegerField()
    flexibility = models.IntegerField()
    adaptability = models.IntegerField()
    communication = models.IntegerField()
    teamwork = models.IntegerField()
    Offensive_synergy = models.IntegerField()
    defensive_synergy = models.IntegerField()
    midfield_synergy = models.IntegerField()
    resupply_synergy = models.IntegerField()
    resupply_efficiency = models.IntegerField()
    accuracy = models.IntegerField()
    survival = models.IntegerField()
    special_usage = models.IntegerField()

    # Snapshot of the unweighted-mean overall at write time (float — mirrors
    # Player.overall_rating's float return).
    overall_rating = models.FloatField()

    # Reserved for LG-05; always NULL in LG-04.
    potential = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["player_id", "season_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["player", "season"],
                name="uniq_player_season_rating",
            )
        ]

    def __str__(self) -> str:
        return (
            f"{self.player.name} — {self.season.name} (ovr {self.overall_rating:.1f})"
        )


class OwnerEvaluation(models.Model):
    """CAR-02 — one immutable owner-mood snapshot per (League, completed Season).

    The annual performance evaluation the owner makes of the Manager
    (``League.current_team``, CAR-01). Records the per-Season factor deltas, the
    per-factor cumulative-capped totals across the tenure, the verdict
    (retained / hot_seat / fired), and the hot-seat warning level. Written once
    via ``get_or_create`` by the lazy writer (``_ensure_owner_evaluations``),
    never updated.

    Tenure boundaries + grace derive from the snapshot chain: a change in
    ``team_managed`` between two consecutive rows (by Season order) marks a NEW
    tenure (the cumulative resets and the grace counter restarts). There is no
    ``tenure_id`` field. ``money_delta`` / ``money_total`` are persisted but
    ALWAYS ``0.0`` this slice (the column exists so a future finance subsystem
    lights up without a migration).
    """

    VERDICT_CHOICES = (
        ("retained", "Retained"),
        ("hot_seat", "Hot seat"),
        ("fired", "Fired"),
    )

    # FIN-05 — why a "fired" verdict was reached. "" (legacy / pre-FIN-05 rows
    # and non-fired rows) and "owner_mood" both render as the mood-firing
    # message; "luxury_tax" renders the distinct luxury-tax message.
    FIRED_REASON_CHOICES = (
        ("", ""),
        ("owner_mood", "Owner mood"),
        ("luxury_tax", "Luxury tax"),
    )

    league = models.ForeignKey(
        "matches.League", on_delete=models.CASCADE, related_name="owner_evaluations"
    )
    season = models.ForeignKey(
        "matches.Season", on_delete=models.CASCADE, related_name="owner_evaluations"
    )
    team_managed = models.ForeignKey(
        "teams.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    # per-Season factor deltas (pre-cap, this Season only)
    wins_delta = models.FloatField()
    playoffs_delta = models.FloatField()
    money_delta = models.FloatField(default=0.0)  # DORMANT — always 0.0

    # per-factor cumulative-capped totals (across the tenure, through this Season)
    wins_total = models.FloatField()
    playoffs_total = models.FloatField()
    money_total = models.FloatField(default=0.0)  # DORMANT — always 0.0

    verdict = models.CharField(max_length=16, choices=VERDICT_CHOICES)
    hot_seat_level = models.PositiveSmallIntegerField(default=0)  # 0 / 1 / 2
    fired_reason = models.CharField(
        max_length=16, choices=FIRED_REASON_CHOICES, default=""
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["league_id", "season_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["league", "season"],
                name="uniq_league_season_owner_evaluation",
            ),
        ]


class TeamSeasonFinance(models.Model):
    """FIN-01 — one immutable per-(Team, Season) finance snapshot.

    The persisted revenue / expense / profit / hype record the finance writer
    (``_ensure_team_finances``) fills and the owner-mood money axis reads.
    Revenue is season-level + deterministic (no RNG, no gauss noise); the
    facilities budget feeds revenue, while scouting / coaching are cost-only
    this slice. ``hype`` carries across seasons (the winp loop). Written once
    via ``get_or_create``-keyed on ``(team, season)`` — never updated, no
    backfill (ADR-0004 disposable-data posture).
    """

    team = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="season_finances",
    )
    season = models.ForeignKey(
        "matches.Season",
        on_delete=models.CASCADE,
        related_name="team_finances",
    )

    # revenue lines
    ticket = models.FloatField(default=0.0)
    national_tv = models.FloatField(default=0.0)
    local_tv = models.FloatField(default=0.0)
    sponsor = models.FloatField(default=0.0)
    merch = models.FloatField(default=0.0)
    # expense lines
    payroll = models.FloatField(default=0.0)
    scouting_cost = models.FloatField(default=0.0)
    coaching_cost = models.FloatField(default=0.0)
    facilities_cost = models.FloatField(default=0.0)
    luxury_tax = models.FloatField(default=0.0)
    min_payroll_penalty = models.FloatField(default=0.0)
    # FIN-04 — health-budget cost line (the fourth ZenGM budget).
    health_cost = models.FloatField(default=0.0)
    # derived (persisted for the audit trail + money axis read)
    revenue = models.FloatField(default=0.0)
    expenses = models.FloatField(default=0.0)
    profit = models.FloatField(default=0.0)
    # carried-across-seasons hype loop
    hype = models.FloatField(default=0.0)
    # FIN-02 — budget levels + games-weight snapshot for the coaching-smoothing
    # window (the develop-curve coaching effect is games-weighted over the last
    # <=3 completed Seasons' TeamSeasonFinance rows).
    budget_scouting = models.PositiveSmallIntegerField(default=34)
    budget_coaching = models.PositiveSmallIntegerField(default=34)
    budget_facilities = models.PositiveSmallIntegerField(default=34)
    games_played = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["season_id", "team_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["team", "season"], name="uniq_team_season_finance"
            )
        ]


class WatchedPlayer(models.Model):
    """ANG-01e -- one Player on an Account's watch list for one League.

    Replaces the browser-session ``watch_lists`` dict, so a watch list follows
    the Account across browsers and survives the move to JWT auth. Read and
    written only through ``matches.league_screen_services`` (``add_watch`` /
    ``remove_watch`` / ``clear_watch_list`` / ``watched_player_ids``), always
    filtered by ``account`` -- the row has no ownership axis of its own.
    """

    account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="watched_players",
    )
    league = models.ForeignKey(
        "matches.League",
        on_delete=models.CASCADE,
        related_name="watched_players",
    )
    player = models.ForeignKey(
        "teams.Player",
        on_delete=models.CASCADE,
        related_name="watched_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "league", "player"],
                name="uniq_account_league_watched_player",
            )
        ]

    def __str__(self) -> str:
        return f"WatchedPlayer(account={self.account_id}, league={self.league_id}, player={self.player_id})"


class SeasonPhase(models.Model):
    """LG-02-Part2a — one ordered phase within a Season's schedule.

    A Season's schedule is composed of one or more phases in ``ordinal``
    order. THIS SLICE only ``round_robin`` has behaviour (it resolves
    fixtures via the existing ``Season.schedule_format`` /
    ``generate_schedule``); the ``tournament`` / ``member_night`` values
    are declared in the enum but inert (Part2b/2c). A Season with zero
    persisted ``SeasonPhase`` rows falls back to a single implicit
    ``round_robin`` phase via ``Season.ordered_phases()`` — see that
    method's ``_implicit_phase`` builder (``pk is None``).
    """

    PHASE_TYPE_CHOICES = (
        ("round_robin", "Round-robin"),
        ("tournament", "Tournament"),
        ("member_night", "Member night"),
    )

    # LG-02-Part2c-3b — the per-phase tournament-mode field. Captures the
    # season-ending (``standings``) vs mid-season (``strength`` / ``unseeded`` /
    # ``random_draw``) flavour of a ``tournament`` phase. All four declared now
    # (the ``member_night`` precedent — declared-but-inert); only ``standings``
    # has build behaviour this slice (``activate_pending_tournament_phase``
    # hardcodes standings-seeding and the default already matches). The
    # mid-season behaviour — relaxing the preceding-RR compose guard + the
    # differential strength/unseeded/random_draw build — is Part2c-3c.
    # ``unseeded`` != ``random_draw``: unseeded randomly seeds the season's
    # existing preset teams; random_draw builds fresh balanced teams from a
    # player pool (reuses the LG-02x-1 ``team_assembly="player_pool"`` machinery).
    TOURNAMENT_MODE_CHOICES = (
        ("standings", "Season-ending: from Standings"),
        ("strength", "Mid-season: by team strength"),
        ("unseeded", "Mid-season: random seed"),
        ("random_draw", "Mid-season: drawn pool -> RR->DE"),
        # CONF-04 — the DERIVED Worlds phase (ADR-0037). Never authored: there is
        # no composer wire token and no UI control for it; ``_ensure_worlds_phase``
        # appends it for a >= 2-Conference Season and the next-Season rollover
        # skips it. ``tournament_mode`` (the PHASE flavour) is the ONLY
        # discriminator — there is deliberately no
        # ``Tournament.qualifier_stage == "worlds"``.
        ("worlds", "Worlds"),
    )

    # LG-02-Part2c-3d — the per-phase tournament FORMAT field. DORMANT this
    # slice (written-but-unread): the build still hardcodes
    # ``format="single_elimination"`` in ``activate_pending_tournament_phase``.
    # All five formats declared now (the ``member_night`` declared-but-inert
    # precedent); the differential build path is a later slice. The
    # ``round_robin_double_elim`` label uses the em-dash arrow (U+2192). These
    # mirror ``Tournament.FORMAT_CHOICES`` byte-for-byte but are INLINED here
    # because ``Tournament`` is defined later in this module.
    TOURNAMENT_FORMAT_CHOICES = (
        ("single_elimination", "Single elimination"),
        ("double_elimination", "Double elimination"),
        ("round_robin", "Round robin"),
        ("round_robin_double_elim", "Round robin → Double elimination"),
        ("swiss", "Swiss"),
    )

    season = models.ForeignKey(
        "matches.Season",
        on_delete=models.CASCADE,
        related_name="phases",
    )
    ordinal = models.PositiveSmallIntegerField()  # 1-based; set explicitly
    phase_type = models.CharField(
        max_length=16,
        choices=PHASE_TYPE_CHOICES,
        default="round_robin",
    )
    # LG-02-Part2b — dormant phase columns (nothing reads them this slice).
    # ``schedule_format`` carries the per-phase wire format: a round_robin
    # phase copies ``Season.schedule_format``; a tournament phase is NULL.
    # ``tournament`` is the forward one-directional embed pointer, ALWAYS
    # NULL in Part2b (the build is Part2c).
    schedule_format = models.CharField(max_length=32, null=True, blank=True)
    tournament = models.ForeignKey(
        "matches.Tournament",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="season_phases",
    )
    # LG-02-Part2c-3b — DORMANT this slice: nothing branches on it yet (the
    # composer always writes the ``"standings"`` default; the read/build path
    # is unchanged). Threaded through PhaseSpec + both creation sites so the
    # carry-forward is forward-compatible for the Part2c-3c picker.
    tournament_mode = models.CharField(
        max_length=16,
        choices=TOURNAMENT_MODE_CHOICES,
        default="standings",
    )
    # LG-02-Part2c-3d landed this column DORMANT; LG-02-Part2c-3e flipped it
    # LIVE — ``activate_pending_tournament_phase`` now builds the embedded
    # Tournament with ``format=phase.tournament_format`` (any of the five
    # FORMAT_CHOICES), alongside the 7 per-format sub-config columns below.
    tournament_format = models.CharField(
        max_length=32,
        choices=TOURNAMENT_FORMAT_CHOICES,
        default="single_elimination",
    )
    # LG-02-Part2c-3d — LIVE: a top-N participant cut applied to the seeded
    # order before the bracket builds. ``0`` = no cut = all enrolled teams.
    tournament_cut = models.PositiveSmallIntegerField(default=0)
    # LG-02-Part2c-3e — per-format sub-config parity with ``Tournament``. These
    # 7 columns mirror ``Tournament``'s sub-config fields and feed the now-live
    # ``tournament_format`` build. Choices tuples are INLINED (NOT referencing
    # ``Tournament.*`` — declared later in this module).
    final_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")), default=1
    )
    semifinal_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")), default=1
    )
    quarterfinal_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")), default=1
    )
    earlier_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")), default=1
    )
    wb_advancers = models.PositiveSmallIntegerField(default=0)
    lb_advancers = models.PositiveSmallIntegerField(default=0)
    swiss_rounds = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordinal"]
        constraints = [
            models.UniqueConstraint(
                fields=["season", "ordinal"],
                name="uniq_season_phase_ordinal",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.season} — phase {self.ordinal} ({self.phase_type})"


class Tournament(models.Model):
    """LG-02a — a standalone single-elimination Tournament (Bracket).

    Decoupled from League / Season (sandbox mode). Each Bracket node is one
    existing 2-round ``Match``. State machine ``setup -> active -> completed``;
    Seeding is editable only in ``setup`` (the bracket is built on the
    setup->active transition, mirroring ``Season.start_season``'s draft->active
    M2M lock).
    """

    FORMAT_CHOICES = (
        ("single_elimination", "Single elimination"),
        ("double_elimination", "Double elimination"),
        ("round_robin", "Round robin"),
        ("round_robin_double_elim", "Round robin → Double elimination"),
        ("swiss", "Swiss"),
        # LG-02x-2 — Sub-groups of 3 / 2 Players with rotating partners. Not
        # offered to a Season phase (TOURNAMENT_FORMAT_CHOICES).
        ("trios", "Trios"),
        ("duos", "Duos"),
    )
    STATE_CHOICES = (
        ("setup", "Setup"),  # participants chosen, Seeding editable, bracket NOT built
        ("active", "Active"),  # bracket built + locked, nodes being played
        ("completed", "Completed"),  # champion crowned
    )

    name = models.CharField(max_length=100)
    format = models.CharField(
        max_length=32, choices=FORMAT_CHOICES, default="single_elimination"
    )
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default="setup")
    created_at = models.DateTimeField(auto_now_add=True)
    # Stamped by advance logic when the final node resolves. SET_NULL — deleting
    # a Team must NOT cascade-delete the Tournament's history.
    champion = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tournaments_won",
    )
    # LG-02x-2 — the winning Sub-group of a Trios / Duos Tournament, whose
    # ``champion`` Team stays NULL (its sides are only together for one Match).
    champion_sub_group = models.ForeignKey(
        "matches.TournamentSubGroup",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # CONF-02 — regional-playoff linkage (ADR-0035). Both NULL for a sandbox
    # Tournament AND for the Season-wide bracket of a 0/1-Conference Season
    # (that one is still reached through SeasonPhase.tournament). Non-NULL ONLY
    # on a regional Tournament: one per Conference of a >= 2-Conference Season's
    # tournament phase.
    #
    # NAMING HAZARD: ``season_phase`` (here, the forward FK, reverse-accessed as
    # ``phase.regional_tournaments``) is NOT ``season_phases`` (the pre-existing
    # reverse manager of ``SeasonPhase.tournament``). One character apart,
    # opposite directions. A regional Tournament has ``season_phase_id`` set and
    # an EMPTY ``season_phases``; a Season-wide embedded Tournament is the
    # reverse.
    season_phase = models.ForeignKey(
        "matches.SeasonPhase",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="regional_tournaments",
    )
    conference = models.ForeignKey(
        "matches.Conference",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tournaments",
    )
    # CONF-03 — which qualification stage this bracket IS (ADR-0036). Blank for a
    # sandbox Tournament AND for the Season-wide embedded bracket of a
    # 0/1-Conference Season. ``regional_playoff`` = a Conference's Regional
    # playoff; ``last_chance`` = its Last-chance qualifier bracket.
    #
    # READ RULE (no backfill — ADR-0004): every read tests ONLY
    # ``qualifier_stage == "last_chance"``. Everything else — including the
    # un-backfilled "" on a CONF-02 regional row created before migration 0059 —
    # is a Regional playoff when ``conference_id`` is set, and not a qualifier
    # bracket at all when it is NULL.
    QUALIFIER_STAGE_CHOICES = (
        ("", "Not a qualifier bracket"),
        ("regional_playoff", "Regional playoff"),
        ("last_chance", "Last-chance qualifier"),
    )
    qualifier_stage = models.CharField(
        max_length=16,
        choices=QUALIFIER_STAGE_CHOICES,
        blank=True,
        default="",
    )
    # LG-02b-2 — per-Bracket-round best-of-N Series escalation. The resolved N
    # for each Bracket node is anchored to its depth from the final (depth 0 =
    # final, 1 = semifinal, 2 = quarterfinal, >= 3 = earlier rounds) and stamped
    # onto every BracketNode at lock time via ``series_length_for_round``. These
    # four slots are set at create-time only and never re-read after lock.
    final_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")),
        default=1,
    )
    semifinal_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")),
        default=1,
    )
    quarterfinal_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")),
        default=1,
    )
    earlier_series_length = models.PositiveSmallIntegerField(
        choices=((1, "Best of 1"), (3, "Best of 3"), (5, "Best of 5")),
        default=1,
    )
    # LG-02c (RR->DE) — the count of top RR-ranked Teams that advance into the
    # Winners bracket (4 / 8 / 16) and the count that advance into the Losers
    # bracket as pre-seeds (0 or wb//2). No choices — the create form's
    # ``rrde_combo`` select is the single source of valid shape combos; the
    # model holds the resolved ints (mirrors ``BracketNode.series_length``).
    # Meaningful only for ``format == "round_robin_double_elim"``; 0 otherwise.
    # LG-02x-3 — ``wb_advancers == 0`` there means every Team: resolved at lock
    # to the participant count and written back (frozen), like ``swiss_rounds``.
    wb_advancers = models.PositiveSmallIntegerField(default=0)
    lb_advancers = models.PositiveSmallIntegerField(default=0)
    # LG-02c (Swiss) — total number of Swiss rounds. 0 = auto (resolved at lock
    # to ceil(log2(N)), clamped to [1, N-1], then written back here — frozen).
    # No choices. Meaningful only for format == "swiss"; 0 otherwise.
    swiss_rounds = models.PositiveSmallIntegerField(default=0)
    # LG-02x-3 — pool play of the two round-robin formats: how many round robins
    # the whole field plays, then an optional **Split pool** (one more round
    # robin inside each half of the standings, still counted in them).
    # Create-time only; ignored by every other format.
    RR_LEGS_CHOICES = (
        (1, "Single round robin"),
        (2, "Double round robin"),
        (3, "Triple round robin"),
    )
    SPLIT_POOL_CHOICES = (
        ("", "No split pool"),
        ("halves", "Top half / bottom half"),
        ("alternating", "Odd ranks / even ranks"),
    )
    rr_legs = models.PositiveSmallIntegerField(choices=RR_LEGS_CHOICES, default=2)
    split_pool = models.CharField(
        max_length=16, choices=SPLIT_POOL_CHOICES, blank=True, default=""
    )
    # LG-02x-2 — Trios / Duos: Matches per Sub-group. Raised at lock to the next
    # number the field can play equally often, and written back (frozen).
    group_matches = models.PositiveSmallIntegerField(default=12)
    # LG-02x-1 (Random Draw) — an ORTHOGONAL team-assembly axis (NOT a new
    # ``format``). ``preset`` (default) is byte-unchanged: participants are
    # chosen Teams. ``player_pool`` (a **Player-pool draw**; ANG-01f renamed it
    # from ``random_draw``) registers individual Players to a pool and a
    # deterministic tier-balanced draw assembles them into marked 6-player
    # Teams; roles re-assign dynamically every Round. Meaningful for any
    # ``format``; the pool/draw/per-Round-roles machinery fires only when
    # ``team_assembly == "player_pool"``. A Player-pool draw played as RR->DE
    # is labelled **Random Draw** (``tournament_services.detail.format_label``).
    # Create-time only.
    TEAM_ASSEMBLY_CHOICES = (
        ("preset", "Preset teams"),
        ("player_pool", "Player pool draw"),
    )
    team_assembly = models.CharField(
        max_length=16, choices=TEAM_ASSEMBLY_CHOICES, default="preset"
    )
    # ANG-01f — the live play-run Job id (ADR-0040, one active play run per
    # Tournament). NULL = no run in flight.
    active_play_job_id = models.CharField(
        max_length=255, null=True, blank=True, default=None
    )
    # LG-02x-1 — how the drawn Teams' role slots are re-assigned each Round.
    # Meaningful only when ``team_assembly == "player_pool"`` (ignored for
    # preset). ``random`` shuffles each team's 6 tier-players into the 6 role
    # slots independently per team per Round; ``per_tier`` draws one
    # tier->slot bijection per Round applied to BOTH teams. Create-time only.
    ROLE_ASSIGNMENT_CHOICES = (
        ("random", "Random per team per Round"),
        ("per_tier", "Per-tier bijection (both teams)"),
    )
    role_assignment_mode = models.CharField(
        max_length=16, choices=ROLE_ASSIGNMENT_CHOICES, default="random"
    )

    # UX-01 — the **Manager**: the Account this row belongs to (ADR-0038).
    # NULL = an **Unmanaged row**: readable AND writable by any authenticated
    # Account, and listed to all of them. SET_NULL so removing an Account in
    # Admin demotes its rows to Unmanaged rather than cascading history away.
    #
    # NAMING HAZARD: ``Team.manager`` (this FK, Team -> Account) is NOT
    # ``Team.managed_in_leagues`` (the reverse accessor of
    # ``League.current_team``, Team -> Leagues). Nor is the **Manager** the
    # **Owner** — that is the fictional boss of ADR-0026, never a login.
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tournaments",
    )

    def __str__(self) -> str:
        return self.name

    @property
    def is_locked(self) -> bool:
        """True iff state != 'setup' (Seeding can no longer be edited)."""
        return self.state != "setup"

    @property
    def group_size(self) -> int:
        """Players per Sub-group: 3 for Trios, 2 for Duos, 0 for any other format."""
        from .group_play import GROUP_SIZES

        return GROUP_SIZES.get(self.format, 0)

    @transaction.atomic
    def lock_and_build(self, *, minimum: int = 4) -> None:
        """setup -> active.

        Validates participant count (>= ``minimum``), builds the BracketNode
        tree from the current Seeding via ``matches.bracket.build_bracket``,
        persists every node, flips state='active'. Raises
        ``django.core.exceptions.ValidationError`` on count < ``minimum`` or
        state != 'setup'.

        CONF-04 — ``minimum`` is the KEYWORD-ONLY participant floor (ADR-0037),
        forwarded to the elimination builders only. Every existing caller keeps
        the default of 4; ``Season.build_pending_worlds_bracket`` alone passes
        ``minimum=2``. Note this is NOT wired to ``MIN_BRACKET_PARTICIPANTS``:
        ``matches/bracket.py`` is a pure module that must not import from this
        one, so the builders' default is the literal 4, and
        ``MIN_BRACKET_PARTICIPANTS`` keeps guarding
        ``_build_tournament_for_phase`` and ``seed_pending_last_chance_brackets``
        independently.
        """
        from .bracket import (
            build_bracket,
            build_double_elim_bracket,
            build_swiss_round,
            ParticipantSpec,
            series_length_for_depth,
            series_length_for_round,
        )

        if self.state != "setup":
            raise ValidationError("Tournament can only be locked from setup state.")
        if self.group_size:
            from .tournament_groups import build_group_play

            build_group_play(self)
            return
        participants = list(self.participants.all())
        if len(participants) < minimum:
            # Message text unchanged even when ``minimum != 4`` (CONF-04) —
            # existing callers and tests pin this exact string.
            raise ValidationError("A tournament requires at least 4 participants.")

        # LG-02c — round-robin (incl. the RR seeding stage of RR->DE): a flat set
        # of BracketNode rows, one per fixture of the ``rr_legs`` round robins.
        # No advancement (advances_to / loser_advances_to stay None), no bye
        # chain. The Split pool and the RR->DE finals are NOT built here — they
        # are deferred until the last RR node resolves (see
        # ``_build_split_pool_if_due`` / ``build_de_finals_if_rr_finished``).
        if self.format in ("round_robin", "round_robin_double_elim"):
            from .schedule_generator import pool_fixtures

            # RR->DE lock-time COUNT validation: the SHAPE (power-of-two wb,
            # lb in {0, wb//2}) is enforced by the create form; the COUNT fit
            # (wb <= n and wb + lb <= n) is validated here.
            if self.format == "round_robin_double_elim":
                n = len(participants)
                if self.wb_advancers == 0:
                    self.wb_advancers, self.lb_advancers = n, 0
                if self.wb_advancers > n:
                    raise ValidationError("wb_advancers exceeds participant count.")
                if self.wb_advancers + self.lb_advancers > n:
                    raise ValidationError(
                        "wb_advancers + lb_advancers exceeds participant count."
                    )

            self._persist_rr_fixtures(
                pool_fixtures([p.team_id for p in participants], self.rr_legs),
                participants,
            )
            self.state = "active"
            self.save(update_fields=["state", "wb_advancers", "lb_advancers"])
            return

        # LG-02c (Swiss) — even-N only, no byes ever; resolve + clamp + freeze
        # the round count; build R1 via the seed "fold"; persist flat,
        # edge-less Swiss nodes (Bo1). Later rounds are DEFERRED to
        # ``advance_swiss_if_round_finished``.
        if self.format == "swiss":
            n = len(participants)
            if n % 2 != 0:
                raise ValidationError("Swiss requires an even number of participants.")

            # Resolve + clamp + freeze the round count.
            total = self.swiss_rounds or math.ceil(math.log2(n))
            total = max(1, min(total, n - 1))
            self.swiss_rounds = total

            # R1 = seed "fold". Sort by Bracket seed asc, split in half,
            # interleave so consecutive pairs are (seed[i], seed[i + n//2]).
            by_seed = sorted(participants, key=lambda p: p.seed)
            half = n // 2
            fold_order: list[int] = []
            for i in range(half):
                fold_order.append(by_seed[i].team_id)
                fold_order.append(by_seed[i + half].team_id)
            seed_by_team = {p.team_id: p.seed for p in participants}
            team_by_id = {p.team_id: p.team for p in participants}

            specs = build_swiss_round(fold_order, seed_by_team, set(), bracket_round=1)
            for spec in specs:
                BracketNode.objects.create(
                    tournament=self,
                    bracket_round=spec.bracket_round,
                    position=spec.position,
                    bracket_type="swiss",
                    team_a=team_by_id[spec.team_a_id],
                    team_b=team_by_id[spec.team_b_id],
                    seed_a=spec.seed_a,
                    seed_b=spec.seed_b,
                    is_bye=False,
                    advances_to_slot=None,
                    loser_advances_to_slot=None,
                    winner=None,
                    series_length=1,
                )
            self.state = "active"
            self.save(update_fields=["state", "swiss_rounds"])
            return

        part_specs = [
            ParticipantSpec(team_id=p.team_id, seed=p.seed) for p in participants
        ]
        is_de = self.format == "double_elimination"
        if is_de:
            specs = build_double_elim_bracket(part_specs, minimum=minimum)
        else:
            specs = build_bracket(part_specs, minimum=minimum)

        # LG-02b-2 — depth-from-final escalation. Single-elim resolves N from
        # depth-from-the-final (max bracket_round); DE specs carry an explicit
        # ``depth`` (distance to GF1) instead. The caller resolves each spec's
        # series_length and hands it to the shared persist helper keyed on the
        # full (bracket_type, bracket_round, position) triple.
        total_rounds = max(spec.bracket_round for spec in specs)
        series_length_by_spec: dict[tuple[str, int, int], int] = {}
        for spec in specs:
            if is_de:
                series_length = series_length_for_depth(
                    spec.depth,
                    final=self.final_series_length,
                    semifinal=self.semifinal_series_length,
                    quarterfinal=self.quarterfinal_series_length,
                    earlier=self.earlier_series_length,
                )
            else:
                series_length = series_length_for_round(
                    spec.bracket_round,
                    total_rounds,
                    final=self.final_series_length,
                    semifinal=self.semifinal_series_length,
                    quarterfinal=self.quarterfinal_series_length,
                    earlier=self.earlier_series_length,
                )
            series_length_by_spec[
                (spec.bracket_type, spec.bracket_round, spec.position)
            ] = series_length

        self._persist_elim_specs(specs, series_length_by_spec)

        self.state = "active"
        self.save(update_fields=["state"])

    def _persist_rr_fixtures(
        self,
        fixtures: "list[ScheduleFixture]",
        participants: "list[TournamentParticipant]",
    ) -> None:
        """One flat, edge-less Bo1 round-robin node per fixture; ``position`` is
        the 0-based index within the matchday, in schedule order."""
        entry_by_team = {p.team_id: p for p in participants}
        pos_by_matchday: dict[int, int] = {}
        for fixture in fixtures:
            position = pos_by_matchday.get(fixture.matchday, 0)
            entry_a = entry_by_team[fixture.team_a_id]
            entry_b = entry_by_team[fixture.team_b_id]
            BracketNode.objects.create(
                tournament=self,
                bracket_round=fixture.matchday,
                position=position,
                bracket_type="round_robin",
                team_a=entry_a.team,
                team_b=entry_b.team,
                seed_a=entry_a.seed,
                seed_b=entry_b.seed,
                is_bye=False,
                series_length=1,
            )
            pos_by_matchday[fixture.matchday] = position + 1

    def _build_split_pool_if_due(self) -> bool:
        """LG-02x-3 — add the **Split pool** once the round robins are resolved.

        The caller has checked that every existing RR node has a winner. Returns
        True when the Split pool was built (pool play goes on), False when there
        is none or it is already there.
        """
        if not self.split_pool:
            return False
        from .schedule_generator import split_pool_fixtures

        participants = list(self.participants.select_related("team"))
        n = len(participants)
        rounds = list(
            self.nodes.filter(bracket_type="round_robin").values_list(
                "bracket_round", flat=True
            )
        )
        if len(rounds) > self.rr_legs * n * (n - 1) // 2:
            return False
        ranked = [row.team_id for row in self.round_robin_standings()]
        self._persist_rr_fixtures(
            split_pool_fixtures(ranked, self.split_pool, after_matchday=max(rounds)),
            participants,
        )
        return True

    def _persist_elim_specs(
        self,
        specs: "list[BracketNodeSpec]",
        series_length_by_spec: dict,
    ) -> None:
        """Persist + wire an elimination (single/double-elim or RR->DE finals)
        spec list.

        Runs the elim persist loop, the ``advances_to`` wiring pass, the
        ``loser_advances_to`` wiring pass, and the ``resolve_bye_chain`` cascade
        pass — shared verbatim by ``lock_and_build`` (single/double-elim) and
        ``build_de_finals_if_rr_finished`` (the deferred RR->DE finals build).
        The caller resolves each spec's ``series_length`` (depth-anchored) and
        passes it via ``series_length_by_spec`` keyed on the full
        ``(bracket_type, bracket_round, position)`` triple — so this helper is
        format-agnostic and the single/double-elim persist behaviour stays
        byte-identical.

        ``team_by_id`` is built from ``self.participants`` (every finalist is an
        enrolled participant, for both the lock path and the deferred build).
        """
        from .bracket import resolve_bye_chain

        team_by_id = {p.team_id: p.team for p in self.participants.all()}
        # The node map is keyed by the full (bracket_type, bracket_round,
        # position) triple so a WB and LB node may share (round, position). For
        # single-elim every node is bracket_type="winners", so the triple still
        # resolves uniquely — output byte-unchanged.
        node_by_pos = {}
        for spec in specs:
            node = BracketNode.objects.create(
                tournament=self,
                bracket_round=spec.bracket_round,
                position=spec.position,
                bracket_type=spec.bracket_type,
                team_a=team_by_id.get(spec.team_a_id),
                team_b=team_by_id.get(spec.team_b_id),
                seed_a=spec.seed_a,
                seed_b=spec.seed_b,
                is_bye=spec.is_bye,
                advances_to_slot=spec.advances_to_slot,
                loser_advances_to_slot=spec.loser_advances_to_slot,
                winner=team_by_id.get(spec.winner_id),
                series_length=series_length_by_spec[
                    (spec.bracket_type, spec.bracket_round, spec.position)
                ],
            )
            node_by_pos[(spec.bracket_type, spec.bracket_round, spec.position)] = node

        # Second pass: wire advances_to self-FKs. The advances_to coord is a
        # 2-tuple (bracket_round, position); resolve its destination bracket_type
        # by searching the persisted nodes (a WB/LB final crosses into the GF).
        def _node_at(coord, prefer_bt):
            if (prefer_bt, coord[0], coord[1]) in node_by_pos:
                return node_by_pos[(prefer_bt, coord[0], coord[1])]
            for (bt, br, pos), nd in node_by_pos.items():
                if br == coord[0] and pos == coord[1]:
                    return nd
            return None

        for spec in specs:
            child = node_by_pos[(spec.bracket_type, spec.bracket_round, spec.position)]
            dirty = []
            if spec.advances_to is not None:
                child.advances_to = _node_at(spec.advances_to, spec.bracket_type)
                dirty.append("advances_to")
            # LG-02c — third pass folded in: wire the loser-drop self-FK (the
            # coord is a (bracket_type, round, position) triple).
            if spec.loser_advances_to is not None:
                ld = spec.loser_advances_to
                child.loser_advances_to = node_by_pos.get((ld[0], ld[1], ld[2]))
                dirty.append("loser_advances_to")
            if dirty:
                child.save(update_fields=dirty)

        # Cascade byes so a top seed's bye is reflected in the next round
        # immediately (and, for DE, collapse Drop byes into the LB). A no-op for
        # RR->DE finals whose field is a power of two (no byes).
        flat = [_node_to_dict(n) for n in node_by_pos.values()]
        for mut in resolve_bye_chain(flat):
            key = (
                mut.get("bracket_type", "winners"),
                mut["bracket_round"],
                mut["position"],
            )
            parent = node_by_pos[key]
            team = team_by_id.get(mut["team_id"])
            if mut["slot"] == "a":
                parent.team_a = team
                parent.seed_a = mut["seed"]
            else:
                parent.team_b = team
                parent.seed_b = mut["seed"]
            parent.save(update_fields=["team_a", "team_b", "seed_a", "seed_b"])

    def find_next_playable_node(self) -> "BracketNode | None":
        """Delegates to ``matches.bracket.find_next_node`` over this
        Tournament's nodes.

        Returns the lowest (bracket_round, position) node with both team slots
        filled, is_bye=False, and match_id IS NULL. None when nothing is ready
        (or completed).
        """
        from .bracket import find_next_node

        nodes = list(
            self.nodes.select_related(
                "advances_to", "loser_advances_to"
            ).prefetch_related("series_matches")
        )
        flat = [_node_to_dict(n) for n in nodes]
        result = find_next_node(flat)
        if result is None:
            return None
        for node in nodes:
            if (
                node.bracket_type == result["bracket_type"]
                and node.bracket_round == result["bracket_round"]
                and node.position == result["position"]
            ):
                return node
        return None

    def _match_dicts_over_nodes(self, node_qs) -> tuple:
        """Assemble the three ``compute_standings`` seam inputs —
        ``(enrolled_teams, completed_matches, season_rounds)`` — from a queryset
        of resolved Bracket nodes (Bo1).

        Factored out of ``_standings_over_nodes`` so callers that need the raw
        ``completed_matches`` dicts (Swiss's match-score points) can reuse the
        same single multi-join walk rather than re-querying the nodes.
        """
        participants = list(self.participants.select_related("team"))
        enrolled_teams = [(p.team_id, p.team.name) for p in participants]

        nodes = list(
            node_qs.select_related("team_a", "team_b").prefetch_related(
                "series_matches__match__game_rounds"
            )
        )

        completed_matches: list[dict] = []
        season_rounds: list[dict] = []
        for node in nodes:
            if node.winner_id is None:
                continue
            series = list(node.series_matches.all())
            if not series:
                continue
            # Bo1 — exactly one played SeriesMatch once resolved.
            match = series[0].match
            if match is None:
                continue
            completed_matches.append(
                {
                    "match_id": match.id,
                    "team_red_id": match.team_red_id,
                    "team_blue_id": match.team_blue_id,
                    # node.winner equals match.winner on a clean win and the
                    # break_tie result on a true tie — never None for a
                    # resolved node.
                    "winner_team_id": node.winner_id,
                    "red_rounds_won": match.red_rounds_won,
                    "blue_rounds_won": match.blue_rounds_won,
                    "red_total_points": match.red_total_points,
                    "blue_total_points": match.blue_total_points,
                    "date_played": match.date_played,
                }
            )
            for gr in match.game_rounds.all():
                season_rounds.append(
                    {
                        "round_id": gr.id,
                        "team_red_id": gr.team_red_id,
                        "team_blue_id": gr.team_blue_id,
                        "red_points": gr.red_points,
                        "blue_points": gr.blue_points,
                        "date_played": gr.date_played,
                    }
                )

        return enrolled_teams, completed_matches, season_rounds

    def _standings_over_nodes(self, node_qs) -> "list[StandingsRow]":
        """Assemble the three ``compute_standings`` seam inputs from a queryset
        of resolved Bracket nodes (Bo1) and return the ranked rows. Shared by
        ``round_robin_standings`` (RR nodes) and ``swiss_standings`` (Swiss
        nodes).
        """
        from .standings import compute_standings

        enrolled_teams, completed_matches, season_rounds = self._match_dicts_over_nodes(
            node_qs
        )
        return compute_standings(completed_matches, enrolled_teams, season_rounds)

    def _match_point_rows(self, node_qs) -> tuple:
        """``compute_standings`` rows with ``league_points`` overridden by the
        per-team 6-point **Match score** sum (``+2`` per Round won, ``+2`` for
        winning the Match), plus the ``completed_matches`` dicts.

        The override is shared by ``round_robin_standings`` (re-ranked by the
        Match-score ladder) and ``swiss_standings`` (re-ranked by the same
        ladder + a Buchholz tiebreak). Returns ``(rows, completed_matches)`` —
        the rows are still in ``compute_standings`` order; the caller re-ranks.
        """
        from dataclasses import replace

        from .standings import compute_standings, match_points_by_team

        enrolled_teams, completed_matches, season_rounds = self._match_dicts_over_nodes(
            node_qs
        )
        rows = compute_standings(completed_matches, enrolled_teams, season_rounds)
        points = match_points_by_team(completed_matches)
        rows = [replace(row, league_points=points.get(row.team_id, 0)) for row in rows]
        return rows, completed_matches

    def round_robin_standings(self) -> "list[StandingsRow]":
        """LG-02c — Standings rows for this round-robin Tournament.

        Assembles the ``compute_standings`` seam inputs from this Tournament's
        resolved round-robin nodes and returns the ranked rows. Used by both the
        engine (champion) and the detail view (standings table). Returns one row
        per enrolled team (zero-filled before any node is played).

        Ranks on **match wins** first, with the accumulated 6-point **Match
        score** (``+2`` per Round won, ``+2`` for winning the Match) as the
        TIEBREAKER between teams level on wins — so a dominant sweep edges out a
        scrappy split win at equal wins, but more wins always ranks higher
        regardless of margin. ``league_points`` carries that per-team Match-score
        sum (the ``"Match Pts"`` column); rows re-rank on the ``(wins desc,
        league_points desc, round_wins desc, total_score desc)`` ladder.
        """
        from .standings import rerank_round_robin

        rows, _ = self._match_point_rows(self.nodes.filter(bracket_type="round_robin"))
        return rerank_round_robin(rows)

    def swiss_standings(self) -> "list[StandingsRow]":
        """LG-02c (Swiss) — Buchholz-re-ranked Standings for this Swiss
        Tournament.

        Swiss ranks on the accumulated 6-point **Match score** (``+2`` per Round
        won, ``+2`` for winning the Match) rather than ``3*wins`` — so a dominant
        sweep (6) outranks a scrappy split win (4) and pairings/Buchholz reflect
        margin, not just the win/loss bit. Each row's ``league_points`` is
        overridden with that per-team Match-score sum; the Buchholz re-rank layer
        (pure) then re-sorts on the locked ladder (``league_points desc →
        Buchholz desc → round_wins desc → total_score desc → team_name asc``) —
        Buchholz sums opponents' ``league_points``, so it inherits the Match-score
        scale automatically.
        """
        from .bracket import swiss_buchholz_rerank

        rows, _ = self._match_point_rows(self.nodes.filter(bracket_type="swiss"))
        opponents_by_team = self._swiss_opponent_graph()
        return swiss_buchholz_rerank(rows, opponents_by_team)

    def _swiss_opponent_graph(self) -> dict[int, list[int]]:
        """LG-02c (Swiss) — the played-pairs opponent graph from the Swiss
        nodes (each Swiss node = one pairing team_a / team_b). Only nodes whose
        both slots are filled count; a rematch contributes to both lists each
        time it was played (Buchholz sums per played pairing).
        """
        graph: dict[int, list[int]] = {}
        for node in self.nodes.filter(bracket_type="swiss"):
            a, b = node.team_a_id, node.team_b_id
            if a is None or b is None:
                continue
            graph.setdefault(a, []).append(b)
            graph.setdefault(b, []).append(a)
        return graph

    def _swiss_played_pairs(self) -> "set[frozenset[int]]":
        """LG-02c (Swiss) — the side-agnostic set of played pairings derived
        from existing Swiss nodes' team_a_id / team_b_id (every node IS a
        pairing).
        """
        pairs: set[frozenset[int]] = set()
        for node in self.nodes.filter(bracket_type="swiss"):
            if node.team_a_id is not None and node.team_b_id is not None:
                pairs.add(frozenset({node.team_a_id, node.team_b_id}))
        return pairs

    @transaction.atomic
    def complete_round_robin_if_finished(self) -> None:
        """LG-02c — crown the Standings leader once every RR node is resolved.

        No-op unless ``format == "round_robin"`` and ``state == "active"``.
        The RR is finished iff every RR node has a winner, the **Split pool**'s
        included (built here when it is due); then the rank-1
        Standings row becomes the champion and ``state`` flips to
        ``"completed"``. Idempotent (a second call after completion is a no-op
        via the state guard).
        """
        if self.format != "round_robin" or self.state != "active":
            return

        nodes = self.nodes.filter(bracket_type="round_robin")
        if any(node.winner_id is None for node in nodes):
            return
        if self._build_split_pool_if_due():
            return

        rows = self.round_robin_standings()
        if not rows:
            return
        self.champion_id = rows[0].team_id
        self.state = "completed"
        self.save(update_fields=["champion", "state"])

    @transaction.atomic
    def build_de_finals_if_rr_finished(self) -> None:
        """LG-02c (RR->DE) — build the deferred Double-elimination finals once
        every RR (seeding-stage) node has resolved.

        Triggered when the last RR node resolves. Guards (in order), no-op
        unless ALL hold:
          1. ``format == "round_robin_double_elim"``.
          2. ``state == "active"``.
          3. every ``bracket_type="round_robin"`` node has a winner.
          4. idempotency: the finals are not already built (no non-RR node
             exists).
          5. no **Split pool** is still to play (it is built here instead).

        When all guards pass, the top ``wb_advancers`` RR-ranked Teams seed the
        Winners bracket and the next ``lb_advancers`` seed the Losers-bracket
        pre-seeds (the rest are eliminated). The finals are built via
        ``build_rr_de_finals_bracket`` and persisted via the shared
        ``_persist_elim_specs`` helper. The Tournament STAYS ``active`` — the
        champion is crowned later by the DE Grand final.
        """
        from .bracket import (
            ParticipantSpec,
            build_rr_de_finals_bracket,
            series_length_for_depth,
        )

        if self.format != "round_robin_double_elim":
            return
        if self.state != "active":
            return
        # Every RR seeding node must be resolved.
        if self.nodes.filter(bracket_type="round_robin", winner__isnull=True).exists():
            return
        # Idempotency: finals already built ⇒ no-op.
        if self.nodes.exclude(bracket_type="round_robin").exists():
            return
        if self._build_split_pool_if_due():
            return

        rows = self.round_robin_standings()
        # Top wb_advancers RR-ranked teams -> WB seeds 1..wb (seed = 1-based RR
        # rank); next lb_advancers -> LB pre-seeds, seeds wb+1..wb+lb; the rest
        # are eliminated (never enter the finals).
        upper = [
            ParticipantSpec(team_id=rows[i].team_id, seed=i + 1)
            for i in range(self.wb_advancers)
        ]
        lower = [
            ParticipantSpec(
                team_id=rows[self.wb_advancers + j].team_id,
                seed=self.wb_advancers + j + 1,
            )
            for j in range(self.lb_advancers)
        ]

        specs = build_rr_de_finals_bracket(upper, lower)
        series_length_by_spec: dict[tuple[str, int, int], int] = {}
        for spec in specs:
            series_length_by_spec[
                (spec.bracket_type, spec.bracket_round, spec.position)
            ] = series_length_for_depth(
                spec.depth,
                final=self.final_series_length,
                semifinal=self.semifinal_series_length,
                quarterfinal=self.quarterfinal_series_length,
                earlier=self.earlier_series_length,
            )

        self._persist_elim_specs(specs, series_length_by_spec)
        # The Tournament STAYS active — the DE Grand final crowns the champion.

    @transaction.atomic
    def advance_swiss_if_round_finished(self) -> None:
        """LG-02c (Swiss) — build the next Swiss round, or crown, when the
        current (highest) Swiss round's last node resolves.

        No-op unless ``format == "swiss"`` and ``state == "active"``. Determine
        the current (highest) Swiss bracket_round; if NOT all its nodes have a
        winner, no-op. If resolved AND ``current_round < swiss_rounds``, build +
        persist the next round's nodes (greedy ranked sweep from
        ``swiss_standings`` + ``_swiss_played_pairs``). If resolved AND
        ``current_round == swiss_rounds``, crown ``swiss_standings()[0]`` and
        complete.
        """
        if self.format != "swiss" or self.state != "active":
            return

        swiss_nodes = list(self.nodes.filter(bracket_type="swiss"))
        current_round = max((n.bracket_round for n in swiss_nodes), default=0)
        if current_round == 0:
            return
        current_nodes = [n for n in swiss_nodes if n.bracket_round == current_round]
        if any(n.winner_id is None for n in current_nodes):
            return  # round not finished

        if current_round < self.swiss_rounds:
            from .bracket import build_swiss_round

            rows = self.swiss_standings()
            ranked_team_ids = [row.team_id for row in rows]
            played_pairs = self._swiss_played_pairs()
            participants = list(self.participants.all())
            seed_by_team = {p.team_id: p.seed for p in participants}
            team_by_id = {p.team_id: p.team for p in participants}
            specs = build_swiss_round(
                ranked_team_ids,
                seed_by_team,
                played_pairs,
                bracket_round=current_round + 1,
            )
            for spec in specs:
                BracketNode.objects.create(
                    tournament=self,
                    bracket_round=spec.bracket_round,
                    position=spec.position,
                    bracket_type="swiss",
                    team_a=team_by_id[spec.team_a_id],
                    team_b=team_by_id[spec.team_b_id],
                    seed_a=spec.seed_a,
                    seed_b=spec.seed_b,
                    is_bye=False,
                    advances_to_slot=None,
                    loser_advances_to_slot=None,
                    winner=None,
                    series_length=1,
                )
            # Tournament STAYS active.
        else:
            rows = self.swiss_standings()
            if rows:
                self.champion_id = rows[0].team_id
                self.state = "completed"
                self.save(update_fields=["champion", "state"])


class TournamentParticipant(models.Model):
    """LG-02a — one Team's enrolment + Bracket seed in a Tournament."""

    tournament = models.ForeignKey(
        Tournament, on_delete=models.CASCADE, related_name="participants"
    )
    team = models.ForeignKey("teams.Team", on_delete=models.CASCADE, related_name="+")
    # 1-based Bracket seed. Lower int = stronger seed. Unique per Tournament.
    seed = models.PositiveIntegerField()

    class Meta:
        ordering = ["seed"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "seed"], name="uniq_tournament_seed"
            ),
            models.UniqueConstraint(
                fields=["tournament", "team"], name="uniq_tournament_team"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tournament.name} #{self.seed} {self.team.name}"


class BracketNode(models.Model):
    """LG-02a — one node = one slot for a single ``Match`` in a Bracket."""

    tournament = models.ForeignKey(
        Tournament, on_delete=models.CASCADE, related_name="nodes"
    )
    # 1-based Bracket round (1 = first round played; max = final).
    bracket_round = models.PositiveIntegerField()
    # 0-based position within the Bracket round, top-to-bottom in the tree.
    position = models.PositiveIntegerField()

    # The two team slots. Either may be NULL pre-Advancement (a later-round node
    # whose feeder nodes have not resolved yet). SET_NULL on Team delete.
    team_a = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    team_b = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # The Bracket seed integers parked alongside each slot, so the tie-break can
    # break on "higher Bracket seed" without re-querying participants and so a
    # bye node can carry its single team's seed forward. NULL when slot empty.
    seed_a = models.PositiveIntegerField(null=True, blank=True)
    seed_b = models.PositiveIntegerField(null=True, blank=True)

    # Advancement pointer: the parent node this node's winner feeds into (NULL
    # for the final node). slot tells the parent which side to fill.
    advances_to = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="feeders",
    )
    advances_to_slot = models.CharField(
        max_length=1,
        null=True,
        blank=True,
        choices=(("a", "team_a"), ("b", "team_b")),
    )
    # A round-1 node a top Bracket seed skips (auto-advanced; never played).
    is_bye = models.BooleanField(default=False)
    # The Team that won (or auto-advanced through) this node. NULL until resolved.
    winner = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # LG-02b-2 — the resolved best-of-N Series length for this node, stamped at
    # lock time by ``Tournament.lock_and_build`` via ``series_length_for_round``
    # (depth-from-final escalation). default=1 so a pre-stamp / bye node reads
    # Bo1. No choices — the four Tournament fields own validation; the node
    # carries the already-resolved int (mirrors how seed_a/seed_b carry ints).
    series_length = models.PositiveSmallIntegerField(default=1)

    # LG-02c — sub-bracket discriminator. Single-elim rows default "winners".
    bracket_type = models.CharField(
        max_length=12,
        choices=(
            ("winners", "Winners bracket"),
            ("losers", "Losers bracket"),
            ("grand_final", "Grand final"),
            ("round_robin", "Round robin"),
            ("swiss", "Swiss"),
            ("group_play", "Group play"),  # LG-02x-2 — Trios / Duos
        ),
        default="winners",
    )
    # LG-02c — Drop pointer: where THIS node's LOSER goes (parallels advances_to
    # / advances_to_slot which carry the WINNER). NULL for LB nodes (their loser
    # is eliminated) and for GF2. SET_NULL — deleting a node must not cascade.
    loser_advances_to = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="loser_feeders",
    )
    loser_advances_to_slot = models.CharField(
        max_length=1,
        null=True,
        blank=True,
        choices=(("a", "team_a"), ("b", "team_b")),
    )

    class Meta:
        ordering = ["bracket_round", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "bracket_type", "bracket_round", "position"],
                name="uniq_tournament_bracket_round_position",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tournament.name} R{self.bracket_round}/{self.position}"


class SeriesMatch(models.Model):
    """LG-02b — one Match within a Bracket node's best-of-N Series."""

    node = models.ForeignKey(
        "matches.BracketNode",
        on_delete=models.CASCADE,
        related_name="series_matches",
    )
    match = models.ForeignKey(
        "matches.Match",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="series_match",
    )
    game_number = models.PositiveIntegerField()
    winner = models.ForeignKey(
        "teams.Team",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering = ["game_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["node", "game_number"], name="uniq_seriesmatch_node_game"
            )
        ]

    def __str__(self) -> str:
        return f"{self.node} game {self.game_number}"


class TournamentSubGroup(models.Model):
    """LG-02x-2 — a trio or duo: Players who stay together for a whole Trios /
    Duos Tournament and are ranked as one.

    Its Players are the ``TournamentPlayerEntry`` rows pointing at it. Every
    Match it plays is on a side Team shared with other Sub-groups.
    """

    tournament = models.ForeignKey(
        "matches.Tournament", on_delete=models.CASCADE, related_name="sub_groups"
    )
    name = models.CharField(max_length=60)
    # Made by the draw: a re-draw replaces it. A registered one is kept.
    is_drawn = models.BooleanField(default=False)
    # The ``is_draw_team`` Teams it plays on, one per set of partners.
    side_teams = models.ManyToManyField("teams.Team", related_name="sub_groups")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "name"], name="uniq_tournament_sub_group_name"
            )
        ]

    def __str__(self) -> str:
        return f"{self.tournament.name} :: {self.name}"


class TournamentPlayerEntry(models.Model):
    """LG-02x-1 — a Player's registration in a Random-Draw Tournament's pool,
    AND the durable record of the draw result.

    The source of truth for ``(player, tier, drawn_team)``. A drawn Team's
    ``slot_*`` FKs hold only the transient per-Round role assignment; the
    (player, tier, team) truth lives here. ``tier`` is ``null`` after pool
    intake / before the draw, ``1..6`` after (tier 1 = strongest band).
    """

    tournament = models.ForeignKey(
        "matches.Tournament",
        on_delete=models.CASCADE,
        related_name="player_entries",
    )
    player = models.ForeignKey(
        "teams.Player",
        on_delete=models.CASCADE,
        related_name="tournament_entries",
    )
    tier = models.PositiveSmallIntegerField(
        null=True, blank=True
    )  # 1..6, null pre-draw
    drawn_team = models.ForeignKey(
        "teams.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drawn_player_entries",
    )
    # LG-02x-2 — the Player's trio / duo; ``tier`` and ``drawn_team`` stay NULL.
    sub_group = models.ForeignKey(
        "matches.TournamentSubGroup",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="entries",
    )

    class Meta:
        ordering = ["tournament_id", "tier", "player_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "player"],
                name="uniq_tournament_player_entry",
            )
        ]

    def __str__(self) -> str:
        return f"{self.tournament.name} :: {self.player.name} (tier {self.tier})"


def count_series_wins(series_matches, team_a_id, team_b_id) -> tuple[int, int]:
    """LG-02b — tally a Bracket node's Series wins per slot from an iterable of
    ``SeriesMatch`` rows. Single source for the ``(wins_a, wins_b)`` derivation
    shared by ``_node_to_dict``, the detail view, and the play engine.
    """
    wins_a = 0
    wins_b = 0
    for sm in series_matches:
        if sm.winner_id is None:
            continue
        if sm.winner_id == team_a_id:
            wins_a += 1
        elif sm.winner_id == team_b_id:
            wins_b += 1
    return wins_a, wins_b


def _node_to_dict(node: "BracketNode") -> dict:
    """Flatten a BracketNode ORM row to the plain dict shape the pure
    ``matches.bracket`` functions consume (LG-02a seam helper).
    """
    advances_to = None
    if node.advances_to_id is not None:
        adv = node.advances_to
        advances_to = (adv.bracket_round, adv.position)
    # LG-02c — loser-drop coord is a 3-tuple (bracket_type, round, position) —
    # the WB->LB Drop crosses brackets, so the coord must carry the destination
    # bracket. (advances_to stays a 2-tuple — deliberate asymmetry.)
    loser_advances_to = None
    if node.loser_advances_to_id is not None:
        ldest = node.loser_advances_to
        loser_advances_to = (ldest.bracket_type, ldest.bracket_round, ldest.position)
    # LG-02b — Series wins per slot (the caller prefetches ``series_matches``).
    wins_a, wins_b = count_series_wins(
        node.series_matches.all(), node.team_a_id, node.team_b_id
    )
    return {
        "bracket_round": node.bracket_round,
        "position": node.position,
        "team_a_id": node.team_a_id,
        "team_b_id": node.team_b_id,
        "seed_a": node.seed_a,
        "seed_b": node.seed_b,
        "is_bye": node.is_bye,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "series_length": node.series_length,
        "winner_id": node.winner_id,
        "advances_to": advances_to,
        "advances_to_slot": node.advances_to_slot,
        # LG-02c — single-elim rows yield ("winners", None, None).
        "bracket_type": node.bracket_type,
        "loser_advances_to": loser_advances_to,
        "loser_advances_to_slot": node.loser_advances_to_slot,
    }


class SharedGameRecord(models.Model):
    """LIVE-09: a Shared game that was played. The Teams and the map are names only, as
    it is not a Round: it cannot be replayed and counts in no career stats."""

    ended_at = models.DateTimeField(auto_now_add=True)
    team_red_name = models.CharField(max_length=200)
    team_blue_name = models.CharField(max_length=200)
    arena_map_name = models.CharField(max_length=200)
    red_points = models.IntegerField()
    blue_points = models.IntegerField()
    #: False when everybody left before the end.
    finished = models.BooleanField()

    def __str__(self) -> str:
        return f"{self.team_red_name} vs {self.team_blue_name}"


class SharedGameResult(models.Model):
    """What one person did with one slot of a Shared game. It belongs to an Account, or
    to a guest by the hash of their browser's id (``matches/shared_results.py``)."""

    game = models.ForeignKey(
        SharedGameRecord, on_delete=models.CASCADE, related_name="results"
    )
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="shared_game_results",
    )
    guest = models.CharField(max_length=64, blank=True, db_index=True)
    #: The name they played under.
    name = models.CharField(max_length=24)
    player_name = models.CharField(max_length=200)
    side = models.CharField(max_length=4)
    role = models.CharField(max_length=20)
    seconds = models.PositiveIntegerField()
    points = models.IntegerField()
    tags = models.PositiveIntegerField()
    shots_missed = models.PositiveIntegerField()
    times_tagged = models.PositiveIntegerField()

    def __str__(self) -> str:
        return f"{self.name} as {self.player_name}"
