from rest_framework import serializers

from matches.api_refs import league_ref, season_ref, team_ref, tournament_ref
from matches.models import (
    Conference,
    GameEvent,
    GameRound,
    League,
    Match,
    PlayerRoundState,
    Season,
    SeasonPhase,
    SharedGameResult,
    Tournament,
)
from matches.services import round_scoreboard
from matches.tournament_services.detail import match_played_in, tournament_fields

_GAME_ROUND_FIELDS = [
    "id",
    "match",
    "round_number",
    "team_red",
    "team_blue",
    "date_played",
    "red_points",
    "blue_points",
    "red_team_eliminated",
    "blue_team_eliminated",
    "eliminated_at",
    "winner",
    "is_completed",
]


class GameEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = GameEvent
        exclude = ["game_round"]


class PlayerRoundStateSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlayerRoundState
        exclude = ["game_round"]


class _TeamNamesMixin(serializers.Serializer):
    """ANG-06c — read-only ``team_red_name`` / ``team_blue_name`` /
    ``winner_name`` (null when ``winner`` is null) for Match and GameRound."""

    team_red_name = serializers.CharField(source="team_red.name", read_only=True)
    team_blue_name = serializers.CharField(source="team_blue.name", read_only=True)
    winner_name = serializers.CharField(
        source="winner.name", read_only=True, allow_null=True
    )


_TEAM_NAME_FIELDS = ["team_red_name", "team_blue_name", "winner_name"]


class GameRoundListSerializer(_TeamNamesMixin, serializers.ModelSerializer):
    """Slim round serializer for list responses — omits player_states."""

    class Meta:
        model = GameRound
        fields = _GAME_ROUND_FIELDS + _TEAM_NAME_FIELDS


class ImportedGameRoundSerializer(GameRoundListSerializer):
    """IMPORT-07: a list Round plus its round of the Imported game."""

    round_in_game = serializers.IntegerField(
        source="actual_game_log.round_in_game", allow_null=True, read_only=True
    )

    class Meta(GameRoundListSerializer.Meta):
        fields = GameRoundListSerializer.Meta.fields + ["round_in_game"]


class ImportedGameSerializer(serializers.Serializer):
    """IMPORT-07: one ``imported_game_services.ImportedGame``."""

    key = serializers.CharField(read_only=True)
    map_name = serializers.CharField(read_only=True)
    started_at = serializers.DateTimeField(read_only=True)
    rounds = ImportedGameRoundSerializer(many=True, read_only=True)


def _played_in_ref(match: Match | None) -> dict | None:
    """``{"kind": "league" | "tournament", "id", "name"}``, or None."""
    source = match_played_in(match) if match is not None else None
    if source is None:
        return None
    if isinstance(source, League):
        return {"kind": "league", **league_ref(source)}
    return {"kind": "tournament", **tournament_ref(source)}


class GameRoundSerializer(_TeamNamesMixin, serializers.ModelSerializer):
    """Full round detail including all player states."""

    player_states = PlayerRoundStateSerializer(many=True, read_only=True)
    # ANG-06d: the Round scoreboard, built by the same ``round_scoreboard`` the
    # Django round page renders (named, ordered, MVP-scored rows per Side).
    scoreboard = serializers.SerializerMethodField()
    # HX-05: as ``timeline/`` sends them, but without upgrading the round's
    # fidelity: [] until that has happened.
    highlights = serializers.SerializerMethodField()
    played_in = serializers.SerializerMethodField()

    class Meta:
        model = GameRound
        # event_log is a legacy text dump; structured data is served via /events/
        fields = (
            _GAME_ROUND_FIELDS
            + _TEAM_NAME_FIELDS
            + ["player_states", "scoreboard", "highlights", "played_in"]
        )

    def get_scoreboard(self, obj: GameRound) -> dict:
        return round_scoreboard(obj)

    def get_highlights(self, obj: GameRound) -> list[dict]:
        return obj.highlights_json or []

    def get_played_in(self, obj: GameRound) -> dict | None:
        return _played_in_ref(obj.match)


class MatchSerializer(_TeamNamesMixin, serializers.ModelSerializer):
    # ANG-06d: ``GameRound`` has no ``Meta.ordering``, so order explicitly;
    # clients read ``round_ids[i]`` as Round ``i + 1``.
    round_ids = serializers.SerializerMethodField()
    # ANG-06c — the existing Match properties, never re-derived here.
    red_total_points = serializers.IntegerField(read_only=True)
    blue_total_points = serializers.IntegerField(read_only=True)
    red_rounds_won = serializers.IntegerField(read_only=True)
    blue_rounds_won = serializers.IntegerField(read_only=True)

    class Meta:
        model = Match
        fields = "__all__"

    def get_round_ids(self, obj: Match) -> list[int]:
        return [
            r.pk for r in sorted(obj.game_rounds.all(), key=lambda r: r.round_number)
        ]


class MatchDetailSerializer(MatchSerializer):
    """One Match: a list row plus the League or Tournament it was played in."""

    played_in = serializers.SerializerMethodField()

    def get_played_in(self, obj: Match) -> dict | None:
        return _played_in_ref(obj)


# ---------------------------------------------------------------------------
# ANG-01d-1 — League / Season (output only; writes bind Django Forms).
# ---------------------------------------------------------------------------


class LeagueSerializer(serializers.ModelSerializer):
    current_team = serializers.SerializerMethodField()
    active_season = serializers.SerializerMethodField()

    class Meta:
        model = League
        fields = [
            "id",
            "name",
            "mode",
            "state",
            "visibility",
            "finance_enabled",
            "challenge_fired_luxury_tax",
            "manager",
            "current_team",
            "free_agent_pool",
            "active_season",
            "created_at",
        ]

    def get_current_team(self, obj: League) -> dict | None:
        return team_ref(obj.current_team) if obj.current_team_id is not None else None

    def get_active_season(self, obj: League) -> dict | None:
        season = obj.active_season
        return season_ref(season) if season is not None else None


_SEASON_LIST_FIELDS = [
    "id",
    "league",
    "name",
    "start_date",
    "state",
    "schedule_format",
    "map_mode",
    "champion_team",
    "created_at",
]


class SeasonListSerializer(serializers.ModelSerializer):
    league = serializers.SerializerMethodField()
    champion_team = serializers.SerializerMethodField()

    class Meta:
        model = Season
        fields = _SEASON_LIST_FIELDS

    def get_league(self, obj: Season) -> dict:
        return league_ref(obj.league)

    def get_champion_team(self, obj: Season) -> dict | None:
        if obj.champion_team_id is None:
            return None
        return team_ref(obj.champion_team)


class SeasonPhaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeasonPhase
        fields = [
            "id",
            "ordinal",
            "phase_type",
            "schedule_format",
            "tournament_mode",
            "tournament_format",
            "tournament_cut",
            "final_series_length",
            "semifinal_series_length",
            "quarterfinal_series_length",
            "earlier_series_length",
            "wb_advancers",
            "lb_advancers",
            "swiss_rounds",
            "tournament",
        ]


class ConferenceSerializer(serializers.ModelSerializer):
    team_ids = serializers.PrimaryKeyRelatedField(
        many=True, read_only=True, source="teams"
    )

    class Meta:
        model = Conference
        fields = ["id", "name", "ordinal", "team_ids"]


class SeasonSerializer(SeasonListSerializer):
    """Season detail: list fields + enrolment / map / snapshot / phases /
    conferences. The 01d-2 play state (``active_play_job_id`` /
    ``play_cancel_requested``) is deliberately excluded."""

    team_ids = serializers.PrimaryKeyRelatedField(
        many=True, read_only=True, source="teams"
    )
    map_pool_ids = serializers.PrimaryKeyRelatedField(
        many=True, read_only=True, source="map_pool"
    )
    phases = SeasonPhaseSerializer(many=True, read_only=True)
    conferences = ConferenceSerializer(many=True, read_only=True)

    class Meta:
        model = Season
        fields = _SEASON_LIST_FIELDS + [
            "team_ids",
            "map_pool_ids",
            "starting_team_ids_json",
            "starting_map_pool_ids_json",
            "map_rotation_ids_json",
            "starting_map_rotation_ids_json",
            "phases",
            "conferences",
        ]


class TournamentSerializer(serializers.ModelSerializer):
    """ANG-01f — a Tournament's own fields (output only).

    Rendered by ``tournament_services.detail.tournament_fields``, the same
    top-level fields ``build_tournament_detail`` carries: ``format_label`` is
    the derived display label ("Random Draw" for a Player-pool draw played as
    RR->DE); ``embedded`` is true for an in-League Tournament, whose
    ``season`` ref is set (null for a sandbox Tournament).
    ``active_play_job_id`` is play-run state and is not exposed here.
    """

    class Meta:
        model = Tournament
        fields = [
            "id",
            "name",
            "format",
            "format_label",
            "state",
            "team_assembly",
            "role_assignment_mode",
            "champion",
            "champion_sub_group",
            "embedded",
            "season",
            "final_series_length",
            "semifinal_series_length",
            "quarterfinal_series_length",
            "earlier_series_length",
            "wb_advancers",
            "lb_advancers",
            "swiss_rounds",
            "group_matches",
            "rr_legs",
            "split_pool",
            "manager",
            "created_at",
        ]

    def to_representation(self, instance: Tournament) -> dict:
        # The one builder the detail payload uses too (byte-identical keys /
        # values, in ``Meta.fields`` order).
        return tournament_fields(instance)


class SharedGameResultSerializer(serializers.ModelSerializer):
    """LIVE-09: one slot someone played, with its game."""

    ended_at = serializers.DateTimeField(source="game.ended_at")
    team_red_name = serializers.CharField(source="game.team_red_name")
    team_blue_name = serializers.CharField(source="game.team_blue_name")
    arena_map_name = serializers.CharField(source="game.arena_map_name")
    red_points = serializers.IntegerField(source="game.red_points")
    blue_points = serializers.IntegerField(source="game.blue_points")
    finished = serializers.BooleanField(source="game.finished")

    class Meta:
        model = SharedGameResult
        fields = [
            "id",
            "ended_at",
            "team_red_name",
            "team_blue_name",
            "arena_map_name",
            "red_points",
            "blue_points",
            "finished",
            "player_name",
            "side",
            "role",
            "seconds",
            "points",
            "tags",
            "shots_missed",
            "times_tagged",
        ]
        read_only_fields = fields
