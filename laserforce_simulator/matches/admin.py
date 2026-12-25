from django.contrib import admin

from .models import (
    BracketNode,
    Conference,
    League,
    Season,
    SeasonPhase,
    Tournament,
    TournamentParticipant,
    TournamentPlayerEntry,
    TournamentSubGroup,
)

# Register your models here.


@admin.register(League)
class LeagueAdmin(admin.ModelAdmin):
    list_display = ("name", "mode", "state", "created_at")


# LG-02-Part2a — SeasonPhase inline (optional) + standalone admin.


class SeasonPhaseInline(admin.TabularInline):
    model = SeasonPhase
    extra = 0


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin):
    list_display = ("name", "league", "state", "schedule_format", "start_date")
    # LG-01j — extend the M2M dual-select widget to cover the new
    # ``map_pool`` field alongside the existing ``teams``.
    filter_horizontal = ("teams", "map_pool")
    inlines = (SeasonPhaseInline,)


@admin.register(SeasonPhase)
class SeasonPhaseAdmin(admin.ModelAdmin):
    list_display = (
        "season",
        "ordinal",
        "phase_type",
        "schedule_format",
        "tournament",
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
    )


# CONF-01 — Conference admin.


@admin.register(Conference)
class ConferenceAdmin(admin.ModelAdmin):
    filter_horizontal = ("teams",)
    list_display = ("season", "ordinal", "name")


# LG-02a — Tournament admin.


class TournamentParticipantInline(admin.TabularInline):
    model = TournamentParticipant
    extra = 0


class BracketNodeInline(admin.TabularInline):
    model = BracketNode
    extra = 0
    fk_name = "tournament"


@admin.register(Tournament)
class TournamentAdmin(admin.ModelAdmin):
    list_display = ("name", "format", "state", "champion", "created_at")
    inlines = (TournamentParticipantInline, BracketNodeInline)


@admin.register(TournamentParticipant)
class TournamentParticipantAdmin(admin.ModelAdmin):
    list_display = ("tournament", "seed", "team")


@admin.register(BracketNode)
class BracketNodeAdmin(admin.ModelAdmin):
    list_display = (
        "tournament",
        "bracket_round",
        "position",
        "team_a",
        "team_b",
        "is_bye",
        "winner",
    )


# LG-02x-1 — Random-Draw player-pool entries.


@admin.register(TournamentPlayerEntry)
class TournamentPlayerEntryAdmin(admin.ModelAdmin):
    list_display = ("tournament", "player", "tier", "drawn_team", "sub_group")


@admin.register(TournamentSubGroup)
class TournamentSubGroupAdmin(admin.ModelAdmin):
    list_display = ("tournament", "name", "is_drawn")
    raw_id_fields = ("side_teams",)
