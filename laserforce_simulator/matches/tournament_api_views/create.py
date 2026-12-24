"""ANG-01f-3 -- the create actions of ``TournamentViewSet``
(``POST /api/tournaments/``, and LG-02x-3's ``templates/`` + ``from-template/``)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from laserforce_simulator.api.exceptions import validate_form_or_raise
from laserforce_simulator.api.forms import plain_form_data
from matches.tournament_services.create import (
    TournamentCreateForm,
    create_tournament,
)
from matches.tournament_services.detail import build_tournament_detail
from matches.tournament_services.templates import (
    TournamentTemplateForm,
    create_tournament_from_template,
)
from matches.tournament_templates import tournament_templates


class CreateActionsMixin:
    """``create``: bind ``TournamentCreateForm`` (400 on bad input), create the
    Tournament stamped with the requester, 201 with the detail payload.
    ``from_template`` does the same for one of the ``templates`` (past events)."""

    def create(self, request: Request) -> Response:
        form = TournamentCreateForm(
            plain_form_data(TournamentCreateForm, request.data), user=request.user
        )
        validate_form_or_raise(form)
        tournament = create_tournament(form, user=request.user)
        return Response(
            build_tournament_detail(tournament), status=status.HTTP_201_CREATED
        )

    @action(detail=False, methods=["get"], url_path="templates", url_name="templates")
    def templates(self, request: Request) -> Response:
        """The past events a Tournament can start from, newest first (not
        paginated)."""
        return Response(
            [
                {
                    "key": t.key,
                    "name": t.name,
                    "year": t.year,
                    "host": t.host,
                    "description": t.description,
                    "team_names": [team.name for team in t.teams],
                }
                for t in tournament_templates()
            ]
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="from-template",
        url_name="from-template",
    )
    def from_template(self, request: Request) -> Response:
        """Create a past event's Tournament with its Teams and Players; 201."""
        form = TournamentTemplateForm(
            plain_form_data(TournamentTemplateForm, request.data)
        )
        validate_form_or_raise(form)
        tournament = create_tournament_from_template(
            form.cleaned_data["template"], user=request.user
        )
        return Response(
            build_tournament_detail(tournament), status=status.HTTP_201_CREATED
        )
