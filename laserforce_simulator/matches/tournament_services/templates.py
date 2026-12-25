"""LG-02x-3 -- creating a Tournament from a **Tournament template** (a past event).

``POST /api/tournaments/from-template/`` binds ``TournamentTemplateForm`` and
calls :func:`create_tournament_from_template`.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any

from django import forms
from django.db import transaction

from matches.models import Tournament, TournamentPlayerEntry
from matches.tournament_services.create import add_preset_participants, rrde_advancers
from matches.tournament_services.sub_groups import add_sub_group
from matches.tournament_templates import (
    TemplateTeam,
    TournamentTemplate,
    tournament_templates,
)
from teams.models import Player, Team
from teams.player_generator import draw_stats
from teams.services import _pop_unique_name, _team_name_exists

if TYPE_CHECKING:
    from django.contrib.auth.base_user import AbstractBaseUser

# Spread of one Player's stats around their rating: enough to give each their
# own strengths, small enough that the real ranking holds.
_STAT_STD_DEV = 8


def _template_choices() -> list[tuple[str, str]]:
    return [(t.key, t.name) for t in tournament_templates()]


class TournamentTemplateForm(forms.Form):
    """The template key: unknown is ``invalid_choice``, absent is ``required``."""

    template = forms.ChoiceField(choices=_template_choices)

    def clean_template(self) -> TournamentTemplate:
        key = self.cleaned_data["template"]
        return next(t for t in tournament_templates() if t.key == key)


@transaction.atomic
def create_tournament_from_template(
    template: TournamentTemplate, *, user: "AbstractBaseUser | None"
) -> Tournament:
    """A new Tournament in ``setup`` with the event's format, and new Teams and
    Players named after its own, all stamped with ``user``. A trio / duo gets a
    Team of its own Players too, and is registered as a Sub-group."""
    manager = user if user is not None and user.is_authenticated else None
    wb_advancers, lb_advancers = (
        rrde_advancers(template.rrde_combo) if template.rrde_combo else (0, 0)
    )
    tournament = Tournament.objects.create(
        name=template.name,
        format=template.format,
        rr_legs=template.rr_legs,
        split_pool=template.split_pool,
        wb_advancers=wb_advancers,
        lb_advancers=lb_advancers,
        manager=manager,
        **_sub_group_fields(template),
    )
    rng = random.Random()
    teams = [
        _create_team(team, template.year, rng=rng, manager=manager)
        for team in template.teams
    ]
    if not template.group_matches:
        add_preset_participants(tournament, teams)
        return tournament
    for source, team in zip(template.teams, teams):
        players = list(team.players.order_by("id"))
        TournamentPlayerEntry.objects.bulk_create(
            TournamentPlayerEntry(tournament=tournament, player=player)
            for player in players
        )
        add_sub_group(tournament, players, name=source.name)
    return tournament


def _sub_group_fields(template: TournamentTemplate) -> dict[str, Any]:
    """The extra fields of a Trios / Duos event (LG-02x-2)."""
    if not template.group_matches:
        return {}
    return {"team_assembly": "player_pool", "group_matches": template.group_matches}


def _create_team(
    source: TemplateTeam,
    year: int,
    *,
    rng: random.Random,
    manager: "AbstractBaseUser | None",
) -> Team:
    # The pool pops from its end: the real name, then "<name> <year>", then "#2".
    name = _pop_unique_name(
        [f"{source.name} {year}", source.name], source.name, _team_name_exists
    )
    team = Team.objects.create(name=name, manager=manager)
    for entry in source.players:
        # These are real people, so their profile (age, height, home) stays blank.
        player = Player.objects.create(
            team=team,
            name=entry.name,
            preferred_roles=list(entry.preferred_roles),
            **draw_stats(rng, entry.rating, _STAT_STD_DEV),
        )
        if entry.slot:
            setattr(team, f"slot_{entry.slot}", player)
    team.save()
    return team
