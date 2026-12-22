import random

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from teams import lfstats_formulas
from teams.constants import LASERFORCE_SITES, PLAYER_NAMES  # noqa: F401


def _random_player_profile() -> dict:
    name = random.choice(PLAYER_NAMES) if PLAYER_NAMES else ""
    age = random.randint(16, 50)
    started_playing_age = random.randint(16, age)
    total_inches = random.randint(48, 82)  # 4'0" – 6'10"
    feet, inches = divmod(total_inches, 12)
    height = f"{feet}'{inches}\""
    home_site = random.choice(LASERFORCE_SITES) if LASERFORCE_SITES else ""
    return {
        "name": name,
        "age": age,
        "started_playing_age": started_playing_age,
        "total_games": random.randint(0, 5000),
        "home_site": home_site,
        "height": height,
    }


ROLE_CHOICES = [
    ("commander", "Commander"),
    ("heavy", "Heavy Weapons"),
    ("scout", "Scout"),
    ("medic", "Medic"),
    ("ammo", "Ammo"),
]


# The magic name identifying the global sandbox free-agent pool Team (LG-00).
# Single source of truth: ``TeamManager.regular()``, ``get_free_agents_team()``
# and the UX-01 ``claim_unmanaged`` command all key off this constant. That
# singleton is a cross-Account shared pool and is deliberately never stamped
# with a ``manager`` -- see ADR-0038 and ``accounts/CLAUDE.md``.
FREE_AGENTS_TEAM_NAME = "Free Agents"


class TeamManager(models.Manager):
    """Default manager for `Team`, plus `regular()` which excludes every
    free-agent pool Team.

    Two kinds of pool Team are hidden: the legacy global sandbox pool
    identified by the magic name ``"Free Agents"`` (LG-00), and every
    per-League pool — any Team referenced by a ``League.free_agent_pool``
    FK (detected via the ``free_agent_pool_for`` reverse relation).
    `Team.objects.all()` still includes them; call sites that want only
    competitive Teams use `Team.objects.regular()` instead.
    """

    def regular(self):
        """All Teams except free-agent pool Teams (global + per-League)."""
        return self.exclude(name=FREE_AGENTS_TEAM_NAME).exclude(
            free_agent_pool_for__isnull=False
        )


class Team(models.Model):
    name = models.CharField(max_length=100)
    created_date = models.DateTimeField(auto_now_add=True)
    wins = models.IntegerField(default=0)
    losses = models.IntegerField(default=0)

    objects = TeamManager()

    slot_commander = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    slot_heavy = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    slot_scout_1 = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    slot_scout_2 = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    slot_medic = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    slot_ammo = models.ForeignKey(
        "Player", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    # LG-02x-1 — marks a Team assembled by a Random-Draw Tournament's draw. A
    # drawn Team references borrowed Players via its slot FKs only (their
    # ``Player.team`` is never reassigned); ownership lives on
    # ``TournamentPlayerEntry``. The flag relaxes the "belongs to this team"
    # roster check below. No FK to Tournament/Match — the durable link lives on
    # TournamentPlayerEntry (avoids a teams -> matches dependency inversion).
    is_draw_team = models.BooleanField(default=False)

    # IMPORT-01 — marks a Team made by importing an Actual game log. Only
    # Players on such Teams are matched when another log is imported.
    is_imported = models.BooleanField(default=False)

    # FIN-04 — manager-editable injury-resolution policy. AI teams stay
    # "auto_sub" (the default).
    INJURY_POLICY_CHOICES = (
        ("auto_sub", "Auto-substitute"),
        ("play_hurt", "Play hurt"),
    )

    # FIN-01 — per-Team budget settings (cost-only this slice). Neutral
    # defaults: DEFAULT_LEVEL=34, ticket_price/cash at their league baseline.
    budget_scouting = models.PositiveSmallIntegerField(default=34)
    budget_coaching = models.PositiveSmallIntegerField(default=34)
    budget_facilities = models.PositiveSmallIntegerField(default=34)
    # FIN-04 — the fourth ZenGM budget: a health-budget cost line + a ratings
    # edge that shortens injury durations.
    budget_health = models.PositiveSmallIntegerField(default=34)
    ticket_price = models.FloatField(default=0.0)
    cash = models.FloatField(default=0.0)

    # FIN-04 — how the Team resolves an injured starter at fixture time.
    injury_policy = models.CharField(
        max_length=16, choices=INJURY_POLICY_CHOICES, default="auto_sub"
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
        related_name="teams",
    )

    def __str__(self):
        return self.name

    @property
    def player_count(self):
        return self.players.count()

    @property
    def players_qs(self):
        return self.players.all()

    @property
    def players_list(self):
        return list(self.players.all())

    @property
    def active_roster(self):
        """Ordered list of (role, player) tuples for filled slots."""
        slots = [
            ("commander", self.slot_commander),
            ("heavy", self.slot_heavy),
            ("scout", self.slot_scout_1),
            ("scout", self.slot_scout_2),
            ("medic", self.slot_medic),
            ("ammo", self.slot_ammo),
        ]
        return [(role, player) for role, player in slots if player is not None]

    @property
    def active_players(self):
        """Players assigned to active slots."""
        return [player for _, player in self.active_roster]

    @property
    def bench_players(self):
        """Players on the team not assigned to any slot."""
        active_ids = {p.pk for p in self.active_players}
        return list(self.players.exclude(pk__in=active_ids))

    @property
    def is_valid_roster(self):
        return not self.roster_errors

    @property
    def roster_errors(self):
        """Return a list of human-readable problems, or [] if valid.

        SM5 roster rules:
        - All 6 slots must be filled
        - Each player appears exactly once (no player can fill multiple slots)
        - Only the Scout ROLE can appear twice (two different Scout players)
        - Players must belong to the team
        """
        errors = []
        all_slots = [
            ("Commander", self.slot_commander, "commander"),
            ("Heavy", self.slot_heavy, "heavy"),
            ("Scout 1", self.slot_scout_1, "scout"),
            ("Scout 2", self.slot_scout_2, "scout"),
            ("Medic", self.slot_medic, "medic"),
            ("Ammo", self.slot_ammo, "ammo"),
        ]
        filled = []
        for slot_name, player, role in all_slots:
            if player is None:
                errors.append(f"missing {slot_name}")
            else:
                filled.append((player, role, slot_name))

        # Check for duplicate players (each player can only appear once)
        player_slots = {}
        for player, role, slot_name in filled:
            if player.pk not in player_slots:
                player_slots[player.pk] = []
            player_slots[player.pk].append((role, slot_name))

        has_duplicate_players = False
        for player_id, slots in player_slots.items():
            if len(slots) > 1:
                # Player appears multiple times — this is always invalid
                has_duplicate_players = True
                slot_names = ", ".join([sname for _, sname in slots])
                # Get player name from filled list
                for p, _, sname in filled:
                    if p.pk == player_id:
                        errors.append(
                            f"{p.name} cannot fill multiple slots: {slot_names}"
                        )
                        break

        # Only check role distribution if there are no duplicate players
        if not has_duplicate_players:
            role_counts = {}
            for player, role, slot_name in filled:
                role_counts[role] = role_counts.get(role, 0) + 1

            for role, count in role_counts.items():
                if count > 2:
                    role_display = dict(ROLE_CHOICES)[role]
                    errors.append(f"{role_display} appears {count} times (max is 2)")
                elif count == 2 and role != "scout":
                    role_display = dict(ROLE_CHOICES)[role]
                    errors.append(
                        f"{role_display} cannot appear twice (Scout-only rule)"
                    )

        # Check that all players belong to team — RELAXED for draw teams
        # (drawn Teams reference borrowed Players via slot FKs; ownership lives
        # on TournamentPlayerEntry, and Player.team is never reassigned by the
        # draw).
        if not self.is_draw_team:
            for player, role, slot_name in filled:
                if player.team_id != self.pk:
                    errors.append(f"{player.name} does not belong to this team")

        return errors


def get_free_agents_team() -> "Team":
    """Return the singleton Free Agents Team, creating it on first call.

    The Free Agents Team is identified by the magic name ``"Free Agents"``
    (no `is_system` flag). Idempotent — subsequent calls return the same
    `Team` row.

    Used by the LG-00 generation flow's ``num_teams = 0`` branch to deposit
    generated players who are not assigned to a regular Team. The row has no
    slot FKs filled, so `is_valid_roster` returns False by design.
    """
    team, _created = Team.objects.get_or_create(name=FREE_AGENTS_TEAM_NAME)
    return team


class Player(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="players")
    name = models.CharField(max_length=100)
    preferred_roles = models.JSONField(default=list, blank=True)

    # Profile fields
    age = models.IntegerField(null=True, blank=True)
    started_playing_age = models.IntegerField(null=True, blank=True)
    total_games = models.IntegerField(default=0)
    home_site = models.CharField(max_length=100, blank=True, default="")
    height = models.CharField(max_length=20, blank=True, default="")

    # IMPORT-01 — the id a Laserforce system gives this person in every log
    # (``#...``); blank for a Player no real log named.
    laserforce_id = models.CharField(max_length=50, blank=True, default="")

    # LG-05 — projected peak overall_rating; set at league_create baseline and
    # each next_season rollover. None for players outside any league flow.
    potential = models.FloatField(null=True, blank=True, default=None)

    # FIN-01 — derived from overall_rating (cap-scaled) at the finance-ensure
    # pass; None for players outside any finance-enabled League flow.
    salary = models.FloatField(null=True, blank=True, default=None)

    # FIN-04 — availability counter. > 0 ⇒ the player is out for that many
    # fixtures; decremented 1 per fixture the player's team plays; reset to 0
    # at the next_season rollover. No injury-type taxonomy.
    games_unavailable = models.PositiveSmallIntegerField(default=0)

    _STAT_VALIDATORS = [MinValueValidator(0), MaxValueValidator(100)]

    # Base stats that affect gameplay (0–100)
    player_awareness = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    game_awareness = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    resource_awareness = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    decision_making = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    positioning = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    stamina = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    speed = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    flexibility = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    adaptability = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    communication = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    teamwork = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    Offensive_synergy = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    defensive_synergy = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    midfield_synergy = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    resupply_synergy = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    resupply_efficiency = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    accuracy = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    survival = models.IntegerField(default=50, validators=_STAT_VALIDATORS)
    special_usage = models.IntegerField(default=50, validators=_STAT_VALIDATORS)

    def stat_for_simulation(self, stat_name: str, role: str) -> int:
        value = getattr(self, stat_name)
        if role in self.preferred_roles:
            boost = lfstats_formulas.DEFAULT_CONSTANTS.preferred_role_boost
            return min(int(value * boost), 100)
        return value

    @property
    def overall_rating(self):
        stats = [
            self.player_awareness,
            self.game_awareness,
            self.resource_awareness,
            self.decision_making,
            self.positioning,
            self.stamina,
            self.speed,
            self.flexibility,
            self.adaptability,
            self.communication,
            self.teamwork,
            self.Offensive_synergy,
            self.defensive_synergy,
            self.midfield_synergy,
            self.resupply_synergy,
            self.resupply_efficiency,
            self.accuracy,
            self.survival,
            self.special_usage,
        ]
        return sum(stats) / len(stats)

    class Meta:
        unique_together = ["team", "name"]

    def __str__(self):
        prefs = ", ".join(self.preferred_roles) if self.preferred_roles else "none"
        return f"{self.name} (prefers: {prefs}) - {self.team.name}"

    def clean(self):
        valid_roles = {r for r, _ in ROLE_CHOICES}
        invalid = [r for r in (self.preferred_roles or []) if r not in valid_roles]
        if invalid:
            raise ValidationError(
                f"Invalid role(s) in preferred_roles: {', '.join(invalid)}"
            )
